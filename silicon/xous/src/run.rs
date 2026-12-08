//! The run: every case and clause of the plan on every core, FIFO and clock.

use crate::events::{self, EventReading, EventVerdict};
use crate::plan::{Case, Plan, Step, Trigger};
use crate::rng::{Entropy, SplitMix64};
use crate::sha256::{hex, Digest};

/// What the app needs from the BIO block. The board build implements it with
/// bao1x-hal; [`crate::fake::FakeBio`] implements it on a host.
pub trait Bio {
    /// Stop every core, set the quantum divider of `core` and program the FIFO level triggers.
    fn setup(&mut self, core: u8, qdiv: u32, triggers: &[Trigger]) -> Result<(), String>;
    /// Load `words` at address 0 of `core` and start it.
    fn start(&mut self, core: u8, words: &[u32]) -> Result<(), String>;
    /// Push one word into `fifo` from the host side.
    fn push(&mut self, fifo: u8, word: u32) -> Result<(), String>;
    /// Read `fifo` until no word arrives for `timeout_ms`. Each word comes with the
    /// milliseconds from the call to its arrival.
    fn drain(&mut self, fifo: u8, timeout_ms: u32) -> Result<Vec<(u32, u32)>, String>;
    /// Stop `core` and empty every FIFO.
    fn stop(&mut self, core: u8) -> Result<(), String>;
    /// Quantum frequency in Hz the chip set for `core`, when it reports one.
    fn quantum_hz(&self, core: u8) -> Option<u32>;
    /// A millisecond clock, for elapsed times.
    fn now_ms(&self) -> u64;
    /// Write `mask` to the host's event set port (`set`) or clear port.
    fn host_event(&mut self, set: bool, mask: u32) -> Result<(), String>;
    /// Load `programs[k]` on core k with the quantum divider `qdiv` and start all
    /// the cores with one write of the control register.
    fn start_together(&mut self, qdiv: u32, programs: &[Vec<u32>]) -> Result<(), String>;
    /// Stop every core.
    fn stop_all(&mut self) -> Result<(), String>;
    /// SFR_EVENT_STATUS as the host reads it.
    fn event_status(&mut self) -> u32;
    /// Wait `ms` milliseconds.
    fn wait_ms(&mut self, ms: u32);
}

#[derive(Clone, Debug, PartialEq)]
pub enum Verdict {
    Match,
    Differs,
    OtherClock,
}

impl Verdict {
    pub fn as_str(&self) -> &'static str {
        match self {
            Verdict::Match => "match",
            Verdict::Differs => "differs",
            Verdict::OtherClock => "other-clock",
        }
    }
}

/// One case or clause word on one core, FIFO and clock.
#[derive(Clone, Debug)]
pub struct Reading {
    pub test: String,
    pub clock: String,
    pub target_hz: u32,
    pub core: u8,
    pub fifo: u8,
    /// The TRNG-filled word, for a clause reading.
    pub word: Option<u32>,
    pub program: Vec<u32>,
    pub expected: Vec<Vec<u32>>,
    pub observed: Vec<Vec<u32>>,
    pub rx_ms: Vec<u32>,
    pub quantum_hz: Option<u32>,
    pub verdict: Verdict,
    pub elapsed_ms: u64,
}

pub struct Outcome {
    pub readings: Vec<Reading>,
    pub events: Vec<EventReading>,
    pub seed: u64,
    pub seed_source: &'static str,
    pub transcript: Vec<String>,
    pub transcript_sha256: String,
    pub digest_engine: &'static str,
}

impl Outcome {
    pub fn matched(&self) -> usize { self.readings.iter().filter(|r| r.verdict == Verdict::Match).count() }

    pub fn score(&self) -> String {
        format!("{} of {} readings match the RTL", self.matched(), self.readings.len())
    }

    /// True when no event reading is outside what the specification permits.
    pub fn events_permitted(&self) -> bool { self.events.iter().all(|r| r.verdict != EventVerdict::Outside) }
}

/// A clause word: the clause's fixed bits with its free bits from the generator.
pub fn clause_word(fixed: u32, free: u32, rng: &mut SplitMix64) -> u32 { fixed | (rng.next_u32() & free) }

fn words(ws: &[u32]) -> String {
    if ws.is_empty() { "-".into() } else { ws.iter().map(|w| format!("{w:#x}")).collect::<Vec<_>>().join(",") }
}

struct Job<'a> {
    test: String,
    case: &'a Case,
    word: Option<u32>,
    program: Vec<u32>,
}

fn run_one(plan: &Plan, bio: &mut dyn Bio, core: u8, clock: usize, job: &Job) -> Result<Reading, String> {
    let c = &plan.clocks[clock];
    let fifo = job.case.fifo;
    let t0 = bio.now_ms();
    bio.setup(core, c.qdiv, &plan.triggers_for(fifo))?;
    bio.start(core, &job.program)?;
    let (mut observed, mut rx_ms) = (Vec::new(), Vec::new());
    for step in &job.case.steps {
        match step {
            Step::Rx => {
                let got = bio.drain(fifo, plan.rx_timeout_ms)?;
                rx_ms.extend(got.iter().map(|(_, ms)| *ms));
                observed.push(got.into_iter().map(|(w, _)| w).collect::<Vec<_>>());
            }
            Step::Tx => bio.push(fifo, plan.sentinel)?,
        }
    }
    let quantum_hz = bio.quantum_hz(core);
    bio.stop(core)?;
    let expected = job.case.expected[&c.id].clone();
    let verdict = match quantum_hz {
        Some(hz) if hz != c.hz => Verdict::OtherClock,
        _ if observed == expected => Verdict::Match,
        _ => Verdict::Differs,
    };
    Ok(Reading {
        test: job.test.clone(),
        clock: c.id.clone(),
        target_hz: c.hz,
        core,
        fifo,
        word: job.word,
        program: job.program.clone(),
        expected,
        observed,
        rx_ms,
        quantum_hz,
        verdict,
        elapsed_ms: bio.now_ms().saturating_sub(t0),
    })
}

fn line(r: &Reading) -> String {
    let rtl = r.expected.iter().map(|g| words(g)).collect::<Vec<_>>().join("|");
    let chip = r.observed.iter().map(|g| words(g)).collect::<Vec<_>>().join("|");
    format!(
        "core={} fifo={} clock={} {} program={} rtl={} chip={} {} {}ms",
        r.core,
        r.fifo,
        r.clock,
        r.test,
        words(&r.program),
        rtl,
        chip,
        r.verdict.as_str(),
        r.elapsed_ms
    )
}

/// Run the whole plan. `only` keeps the cases and clauses whose name it accepts.
pub fn run_plan(
    plan: &Plan,
    bio: &mut dyn Bio,
    entropy: &mut dyn Entropy,
    mut digest: Box<dyn Digest>,
    only: &dyn Fn(&str) -> bool,
) -> Result<Outcome, String> {
    let seed = entropy.seed();
    let mut rng = SplitMix64::new(seed);
    let mut readings = Vec::new();
    let mut transcript = vec![format!("seed {seed:#018x} ({})", entropy.source())];
    digest.update(transcript[0].as_bytes());
    digest.update(b"\n");
    for &core in &plan.cores {
        for &fifo in &plan.fifos {
            for clock in 0..plan.clocks.len() {
                let mut jobs = Vec::new();
                for case in plan.cases.iter().filter(|c| c.fifo == fifo && only(&c.id)) {
                    jobs.push(Job { test: case.id.clone(), case, word: None, program: case.words.clone() });
                }
                for cl in plan.clauses.iter().filter(|c| c.fifo == fifo && only(&c.label)) {
                    let case = plan.case(&cl.case, fifo).ok_or("clause without its case")?;
                    for n in 0..plan.words_per_clause {
                        let w = clause_word(cl.fixed, cl.free, &mut rng);
                        let mut program = case.words.clone();
                        program[cl.slot] = w;
                        jobs.push(Job { test: format!("{}#{n}", cl.label), case, word: Some(w), program });
                    }
                }
                for job in &jobs {
                    let r = run_one(plan, bio, core, clock, job)?;
                    let l = line(&r);
                    digest.update(l.as_bytes());
                    digest.update(b"\n");
                    transcript.push(l);
                    readings.push(r);
                }
            }
        }
    }
    let mut event_readings = Vec::new();
    for clock in 0..plan.clocks.len() {
        for case in plan.events.iter().filter(|e| only(&e.id)) {
            for n in 0..plan.event_repeats {
                let r = events::run_one(plan, bio, case, clock, n)?;
                let l = events::line(&r);
                digest.update(l.as_bytes());
                digest.update(b"\n");
                transcript.push(l);
                event_readings.push(r);
            }
        }
    }
    let digest_engine = digest.engine();
    Ok(Outcome {
        readings,
        events: event_readings,
        seed,
        seed_source: entropy.source(),
        transcript,
        transcript_sha256: hex(&digest.finish()),
        digest_engine,
    })
}
