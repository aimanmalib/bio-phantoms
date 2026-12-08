//! The run logic against the stand-in BIO block and the repository plan.

use bio_phantoms_check::events::EventVerdict;
use bio_phantoms_check::fake::FakeBio;
use bio_phantoms_check::json::{document, exit_code, Meta};
use bio_phantoms_check::plan::{parse, Plan, Step};
use bio_phantoms_check::rng::{FixedSeed, SplitMix64};
use bio_phantoms_check::run::{clause_word, run_plan, Bio, Outcome, Verdict};
use bio_phantoms_check::sha256::Sha256;

fn plan() -> Plan { parse(include_str!("../plan.txt")).unwrap() }

fn run(plan: &Plan, bio: &mut FakeBio, seed: u64) -> Outcome {
    run_plan(plan, bio, &mut FixedSeed(seed), Box::new(Sha256::default()), &|_| true).unwrap()
}

#[test]
fn every_core_fifo_clock_case_and_clause_is_read() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    let o = run(&p, &mut bio, 7);
    let per_fifo_clock = p.cases.len() / p.fifos.len()
        + p.clauses.len() / p.fifos.len() * p.words_per_clause as usize;
    assert_eq!(o.readings.len(), p.cores.len() * p.fifos.len() * p.clocks.len() * per_fifo_clock);
    assert_eq!(o.matched(), o.readings.len());
    assert_eq!(exit_code(&o), 0);
    for core in &p.cores {
        for fifo in &p.fifos {
            assert!(o.readings.iter().any(|r| r.core == *core && r.fifo == *fifo && r.word.is_some()));
        }
    }
}

#[test]
fn host_pushes_go_to_the_case_fifo() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    run(&p, &mut bio, 1);
    let tx_cases = p.cases.iter().filter(|c| c.steps.contains(&Step::Tx)).count();
    assert!(tx_cases > 0);
    for fifo in &p.fifos {
        assert!(bio.pushed().iter().any(|(f, w)| f == fifo && *w == p.sentinel));
    }
}

#[test]
fn clause_words_keep_fixed_bits_and_vary_free_bits() {
    let p = plan();
    let mut rng = SplitMix64::new(3);
    for cl in &p.clauses {
        let ws: Vec<u32> = (0..64).map(|_| clause_word(cl.fixed, cl.free, &mut rng)).collect();
        assert!(ws.iter().all(|w| w & !cl.free == cl.fixed), "{}", cl.label);
        if cl.free != 0 {
            assert!(ws.iter().any(|w| *w != ws[0]), "{} words never change", cl.label);
        }
    }
}

#[test]
fn same_seed_same_words_and_digest() {
    let p = plan();
    let a = run(&p, &mut FakeBio::new(&p), 42);
    let b = run(&p, &mut FakeBio::new(&p), 42);
    let c = run(&p, &mut FakeBio::new(&p), 43);
    let words = |o: &Outcome| o.readings.iter().filter_map(|r| r.word).collect::<Vec<_>>();
    assert_eq!(words(&a), words(&b));
    assert_eq!(a.transcript_sha256, b.transcript_sha256);
    assert_ne!(words(&a), words(&c));
    assert_ne!(a.transcript_sha256, c.transcript_sha256);
}

#[test]
fn a_silent_core_is_reported_as_differs() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    bio.silent.push(("t0-control".into(), 2));
    let o = run(&p, &mut bio, 1);
    let bad: Vec<_> = o.readings.iter().filter(|r| r.verdict != Verdict::Match).collect();
    assert_eq!(bad.len(), p.fifos.len() * p.clocks.len());
    assert!(bad.iter().all(|r| r.core == 2 && r.test == "t0-control" && r.verdict == Verdict::Differs));
    assert_eq!(exit_code(&o), 1);
    assert!(o.score().starts_with(&format!("{} of {}", o.readings.len() - bad.len(), o.readings.len())));
}

#[test]
fn another_quantum_frequency_is_other_clock() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    bio.report_hz = Some(1);
    let o = run(&p, &mut bio, 1);
    assert!(o.readings.iter().all(|r| r.verdict == Verdict::OtherClock));
}

#[test]
fn a_program_outside_the_plan_is_refused() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    assert!(bio.start(0, &[0x13, 0x6f]).is_err());
    let cl = &p.clauses[0];
    let mut prog = p.case(&cl.case, cl.fifo).unwrap().words.clone();
    prog[cl.slot] = (cl.fixed ^ 1) | (prog[cl.slot] & cl.free);
    assert!(bio.start(0, &prog).is_err());
}

#[test]
fn result_document_has_the_board_schema_fields() {
    let p = plan();
    let o = run(&p, &mut FakeBio::new(&p), 5);
    let m = Meta { started: "s", finished: "f", firmware: None, host: "h", plan_sha256: "x" };
    let doc = document(&p, &o, &m);
    for key in [
        "schema", "started", "finished", "status", "exit", "score", "port", "firmware", "min_firmware", "host",
        "expected_sha256", "rtl_sha256", "results", "transcript", "seed", "transcript_sha256", "digest_engine",
        "events_summary", "events",
    ] {
        assert!(doc.contains(&format!("\"{key}\": ")), "missing {key}");
    }
    assert!(doc.contains("\"schema\": \"bio-phantoms.board-result.v1\""));
    assert_eq!(doc.matches("\"verdict\": ").count(), o.readings.len() + o.events.len());
}

#[test]
fn every_event_case_runs_on_every_clock_and_repeat() {
    let p = plan();
    let o = run(&p, &mut FakeBio::new(&p), 3);
    assert_eq!(o.events.len(), p.events.len() * p.clocks.len() * p.event_repeats as usize);
    // The stand-in applies every write, so each reading is the merged value.
    assert!(o.events.iter().all(|r| r.verdict == EventVerdict::Merged));
    assert_eq!(exit_code(&o), 0);
    let lines = o.transcript.iter().filter(|l| l.starts_with("event ")).count();
    assert_eq!(lines, o.events.len());
}

#[test]
fn an_event_status_outside_the_specification_fails_the_run() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    // A bit no case writes or starts with.
    bio.event_status = Some(0x0080_0000);
    let o = run(&p, &mut bio, 3);
    assert!(o.events.iter().all(|r| r.verdict == EventVerdict::Outside));
    assert!(!o.events_permitted());
    assert_eq!(exit_code(&o), 1);
    assert_eq!(o.matched(), o.readings.len());
}

#[test]
fn event_cases_start_from_the_cleared_register() {
    let p = plan();
    let mut bio = FakeBio::new(&p);
    bio.host_event(true, 0x00ff_ffff).unwrap();
    let o = run(&p, &mut bio, 3);
    // Stale bits from before the run are cleared by each case.
    assert!(o.events.iter().all(|r| r.verdict == EventVerdict::Merged));
}
