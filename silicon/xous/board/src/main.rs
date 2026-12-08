//! Board build of `bio-phantoms-check`: runs the plan on the chip once, then prints
//! the result file on the USB serial console between two marker lines every
//! `print_every_s` seconds; `silicon/xous/capture.py` saves one copy.
//!
//! * BIO block: `bao1x_hal::bio::Bio`. The app claims all four cores and all four
//!   FIFOs, loads each program with `init_core` (quantum divider from the plan's
//!   `sfr_qdiv` value) and reads and writes the FIFOs through one handle per FIFO.
//!   Event cases write SFR_EVENT_SET / SFR_EVENT_CLR and read SFR_EVENT_STATUS
//!   through FIFO0's page (the RTL aliases them there) and start the four cores
//!   with one `set_core_state` request, which is one write of SFR_CTRL.
//! * Seed: the kernel's TRNG pool (`xous::create_server_id`, the source the Dabao
//!   TRNG service seeds from).
//! * Digest: the software SHA-256 of the library. The hash engine has no driver for
//!   a process under virtual memory at the pinned commit (see README.md).
//! * Process: the app is its own Xous process, so it reaches the BIO block only
//!   through the BIO server and the four FIFO pages the server maps for it.

use std::time::{Duration, Instant};

use bao1x_api::bio::*;
use bao1x_api::bio_resources::*;
use bao1x_hal::bio::{Bio as HalBio, CoreCsr};
use bio_phantoms_check::events;
use bio_phantoms_check::json::{document, exit_code, Meta};
use bio_phantoms_check::plan::{parse, Plan, Trigger};
use bio_phantoms_check::rng::Entropy;
use bio_phantoms_check::run::{run_plan, Bio};
use bio_phantoms_check::sha256::{hex, Digest, Sha256};
use utralib::utra::bio_bdma;

const PLAN: &str = include_str!("../../plan.txt");
const BEGIN: &str = "----- BEGIN bio-phantoms result -----";
const END: &str = "----- END bio-phantoms result -----";
/// The FIFOs are eight words deep; a push waits while this many are queued.
const FIFO_DEPTH: u32 = 8;
/// Words read back from one FIFO before `stop` gives up emptying it.
const EMPTY_LIMIT: usize = 64;

const CORES: [BioCore; 4] = [BioCore::Core0, BioCore::Core1, BioCore::Core2, BioCore::Core3];
const FIFOS: [Fifo; 4] = [Fifo::Fifo0, Fifo::Fifo1, Fifo::Fifo2, Fifo::Fifo3];

struct ChipBio {
    hal: HalBio,
    grant: ResourceGrant,
    // `csrs[k]` borrows the page of `handles[k]`; both live as long as the app.
    csrs: Vec<CoreCsr>,
    _handles: Vec<CoreHandle>,
    qdiv: u32,
    hz: [Option<u32>; 4],
    loaded: [bool; 4],
    t0: Instant,
}

fn err<E: core::fmt::Debug>(what: &str) -> impl Fn(E) -> String + '_ { move |e| format!("{what}: {e:?}") }

impl ChipBio {
    fn new() -> Result<Self, String> {
        let hal = HalBio::new();
        let spec = ResourceSpec {
            claimer: "bio-phantoms-check".to_string(),
            cores: CORES.iter().map(|c| CoreRequirement::Specific(*c)).collect(),
            fifos: FIFOS.to_vec(),
            static_pins: vec![],
            dynamic_pin_count: 0,
        };
        let grant = hal.claim_resources(&spec).map_err(err("claim cores and FIFOs"))?;
        let mut handles = Vec::new();
        for f in FIFOS {
            // safety: the handle is kept in `_handles` for as long as its CSR is used.
            let h = unsafe { hal.get_core_handle(f) }.map_err(err("FIFO handle"))?;
            handles.push(h.ok_or(format!("no handle left for {f:?}"))?);
        }
        let csrs = handles.iter().map(CoreCsr::from_handle).collect();
        Ok(Self { hal, grant, csrs, _handles: handles, qdiv: 0, hz: [None; 4], loaded: [false; 4], t0: Instant::now() })
    }

    fn level(&self, fifo: u8) -> u32 {
        let c = &self.csrs[fifo as usize].csr;
        match fifo {
            0 => c.rf(bio_bdma::SFR_FLEVEL_PCLK_REGFIFO_LEVEL0),
            1 => c.rf(bio_bdma::SFR_FLEVEL_PCLK_REGFIFO_LEVEL1),
            2 => c.rf(bio_bdma::SFR_FLEVEL_PCLK_REGFIFO_LEVEL2),
            _ => c.rf(bio_bdma::SFR_FLEVEL_PCLK_REGFIFO_LEVEL3),
        }
    }

    fn read(&self, fifo: u8) -> u32 {
        let c = &self.csrs[fifo as usize].csr;
        match fifo {
            0 => c.r(bio_bdma::SFR_RXF0),
            1 => c.r(bio_bdma::SFR_RXF1),
            2 => c.r(bio_bdma::SFR_RXF2),
            _ => c.r(bio_bdma::SFR_RXF3),
        }
    }

    fn load(&mut self, core: u8, words: &[u32], qdiv: u32) -> Result<(), String> {
        let i = core as usize;
        if self.loaded[i] {
            self.hal.de_init_core(CORES[i]).map_err(err("release core"))?;
            self.loaded[i] = false;
        }
        let code: Vec<u8> = words.iter().flat_map(|w| w.to_le_bytes()).collect();
        // sfr_qdiv holds the integer divider in bits 31:16 and the fraction in bits 15:8.
        let divider = ClockMode::FixedDivider((qdiv >> 16) as u16, ((qdiv >> 8) & 0xff) as u8);
        self.hz[i] = self
            .hal
            .init_core(CORES[i], (&code, None), CoreConfig { clock_mode: divider })
            .map_err(err("load program"))?;
        self.loaded[i] = true;
        Ok(())
    }

    fn run_state(&mut self, core: Option<u8>, setting: CoreRunSetting) -> Result<(), String> {
        let mut which = [CoreRunSetting::Unchanged; 4];
        match core {
            Some(c) => which[c as usize] = setting,
            None => which = [setting; 4],
        }
        self.hal.set_core_state(which).map_err(err("core run state"))
    }
}

impl Bio for ChipBio {
    fn setup(&mut self, _core: u8, qdiv: u32, triggers: &[Trigger]) -> Result<(), String> {
        self.run_state(None, CoreRunSetting::Stop)?;
        self.qdiv = qdiv;
        for t in triggers {
            self.hal
                .setup_fifo_event_triggers(FifoEventConfig {
                    which: FIFOS[t.fifo as usize],
                    trigger_slot: TriggerSlot::new_with_raw_value(t.slot),
                    level: FifoLevel::new_with_raw_value(t.level),
                    trigger_less_than: t.lt,
                    trigger_greater_than: t.gt,
                    trigger_equal_to: t.eq,
                })
                .map_err(err("FIFO trigger"))?;
        }
        Ok(())
    }

    fn start(&mut self, core: u8, words: &[u32]) -> Result<(), String> {
        self.load(core, words, self.qdiv)?;
        self.run_state(Some(core), CoreRunSetting::Start)
    }

    fn push(&mut self, fifo: u8, word: u32) -> Result<(), String> {
        let start = Instant::now();
        while self.level(fifo) >= FIFO_DEPTH {
            if start.elapsed() > Duration::from_secs(1) {
                return Err(format!("FIFO{fifo} stayed full"));
            }
        }
        let c = &mut self.csrs[fifo as usize].csr;
        match fifo {
            0 => c.wo(bio_bdma::SFR_TXF0, word),
            1 => c.wo(bio_bdma::SFR_TXF1, word),
            2 => c.wo(bio_bdma::SFR_TXF2, word),
            _ => c.wo(bio_bdma::SFR_TXF3, word),
        }
        Ok(())
    }

    fn drain(&mut self, fifo: u8, timeout_ms: u32) -> Result<Vec<(u32, u32)>, String> {
        let call = Instant::now();
        let timeout = Duration::from_millis(timeout_ms as u64);
        let mut got = Vec::new();
        loop {
            let wait = Instant::now();
            while self.level(fifo) == 0 {
                if wait.elapsed() > timeout {
                    return Ok(got);
                }
            }
            got.push((self.read(fifo), call.elapsed().as_millis() as u32));
        }
    }

    fn stop(&mut self, core: u8) -> Result<(), String> {
        self.run_state(Some(core), CoreRunSetting::Stop)?;
        for f in 0..FIFOS.len() as u8 {
            for _ in 0..EMPTY_LIMIT {
                if self.level(f) == 0 {
                    break;
                }
                self.read(f);
            }
        }
        Ok(())
    }

    fn quantum_hz(&self, core: u8) -> Option<u32> { self.hz[core as usize] }

    fn now_ms(&self) -> u64 { self.t0.elapsed().as_millis() as u64 }

    fn host_event(&mut self, set: bool, mask: u32) -> Result<(), String> {
        let c = &mut self.csrs[0].csr;
        if set {
            c.wo(bio_bdma::SFR_EVENT_SET, mask);
        } else {
            c.wo(bio_bdma::SFR_EVENT_CLR, mask);
        }
        Ok(())
    }

    fn start_together(&mut self, qdiv: u32, programs: &[Vec<u32>]) -> Result<(), String> {
        for (k, words) in programs.iter().enumerate() {
            self.load(k as u8, words, qdiv)?;
        }
        self.run_state(None, CoreRunSetting::Start)
    }

    fn stop_all(&mut self) -> Result<(), String> { self.run_state(None, CoreRunSetting::Stop) }

    fn event_status(&mut self) -> u32 { self.csrs[0].csr.r(bio_bdma::SFR_EVENT_STATUS) }

    fn wait_ms(&mut self, ms: u32) { std::thread::sleep(Duration::from_millis(ms as u64)); }
}

impl Drop for ChipBio {
    fn drop(&mut self) {
        for (i, loaded) in self.loaded.iter().enumerate() {
            if *loaded {
                self.hal.de_init_core(CORES[i]).ok();
            }
        }
        self.hal.release_resources(self.grant.grant_id).ok();
    }
}

/// The seed: 64 bits from the kernel's TRNG pool.
struct KernelTrng;

impl Entropy for KernelTrng {
    fn seed(&mut self) -> u64 {
        let id = xous::create_server_id().expect("kernel TRNG").to_array();
        ((id[0] as u64) << 32) | id[1] as u64
    }

    fn source(&self) -> &'static str { "trng (kernel pool)" }
}

/// Runs the plan once and returns the lines to print: the result file between the
/// markers and the score, or the error.
fn run(plan: &Plan) -> Vec<String> {
    match run_once(plan) {
        Ok(lines) => lines,
        Err(e) => vec![format!("bio-phantoms-check: {e}")],
    }
}

fn run_once(plan: &Plan) -> Result<Vec<String>, String> {
    let mut plan_digest = Box::new(Sha256::default());
    plan_digest.update(PLAN.as_bytes());
    let plan_sha = hex(&plan_digest.finish());
    let mut bio = ChipBio::new()?;
    let version = bio.hal.get_version();
    let t0 = Instant::now();
    let outcome = run_plan(plan, &mut bio, &mut KernelTrng, Box::new(Sha256::default()), &|_| true)?;
    let commit = option_env!("BIO_PHANTOMS_XOUS_COMMIT").unwrap_or("unknown commit");
    let firmware = format!("xous-core {commit} (BIO version {version:#x})");
    let finished = format!("{} ms after start", t0.elapsed().as_millis());
    let meta = Meta {
        started: "board clock not set",
        finished: &finished,
        firmware: Some(&firmware),
        host: "dabao (bio-phantoms-board, Xous process)",
        plan_sha256: &plan_sha,
    };
    let mut lines = vec![BEGIN.to_string()];
    lines.extend(document(plan, &outcome, &meta).lines().map(str::to_string));
    lines.push(END.to_string());
    lines.push(format!("Score: {} (exit {})", outcome.score(), exit_code(&outcome)));
    lines.push(format!("Event register: {}", events::summary(&outcome.events)));
    Ok(lines)
}

fn main() -> ! {
    log_server::init_wait().unwrap();
    log::set_max_level(log::LevelFilter::Info);
    let plan = match parse(PLAN) {
        Ok(p) => p,
        Err(e) => {
            log::error!("bio-phantoms-check: {e}");
            xous::terminate_process(2)
        }
    };
    log::info!("bio-phantoms-check: starting in {} s", plan.start_delay_s);
    std::thread::sleep(Duration::from_secs(plan.start_delay_s as u64));
    let lines = run(&plan);
    // Print the same copy again and again, so a console opened late still gets one.
    loop {
        for line in &lines {
            println!("{line}");
        }
        std::thread::sleep(Duration::from_secs(plan.print_every_s.max(1) as u64));
    }
}
