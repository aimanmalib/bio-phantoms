//! A host stand-in for the BIO block. It answers each program with the words the
//! plan says the RTL gives, so the run logic, the clause words and the result file
//! are tested without a chip. It is not a model of the chip. Event cases see every
//! core's write applied (the specification's `merge` reading), unless a test sets
//! `event_status` to answer with a fixed value.

use crate::plan::{Case, Plan, Trigger, EVENT_FREE_MASK};
use crate::run::Bio;

pub struct FakeBio {
    plan: Plan,
    clock: Option<String>,
    running: Option<(String, u8)>,
    rx_step: usize,
    pushed: Vec<(u8, u32)>,
    ms: u64,
    /// Readings to answer with no words: (case id, core).
    pub silent: Vec<(String, u8)>,
    /// Quantum frequency to report instead of the plan's.
    pub report_hz: Option<u32>,
    events: u32,
    /// SFR_EVENT_STATUS to report instead of the merged writes.
    pub event_status: Option<u32>,
}

impl FakeBio {
    pub fn new(plan: &Plan) -> Self {
        FakeBio {
            plan: plan.clone(),
            clock: None,
            running: None,
            rx_step: 0,
            pushed: Vec::new(),
            ms: 0,
            silent: Vec::new(),
            report_hz: None,
            events: 0,
            event_status: None,
        }
    }

    /// The case a program belongs to: the case's own words, or the case's words
    /// with one slot holding a word of a clause that names that case.
    pub fn case_of(&self, words: &[u32]) -> Option<&Case> {
        self.plan.cases.iter().find(|c| {
            c.words.len() == words.len()
                && (c.words == words
                    || self.plan.clauses.iter().any(|cl| {
                        cl.case == c.id
                            && cl.fifo == c.fifo
                            && words[cl.slot] & !cl.free == cl.fixed
                            && words.iter().zip(&c.words).enumerate().all(|(i, (a, b))| i == cl.slot || a == b)
                    }))
        })
    }

    /// Words pushed from the host side, in order.
    pub fn pushed(&self) -> &[(u8, u32)] { &self.pushed }
}

impl Bio for FakeBio {
    fn setup(&mut self, _core: u8, qdiv: u32, triggers: &[Trigger]) -> Result<(), String> {
        let c = self.plan.clocks.iter().find(|c| c.qdiv == qdiv).ok_or("divider not in the plan")?;
        if triggers.is_empty() {
            return Err("no FIFO triggers".into());
        }
        self.clock = Some(c.id.clone());
        Ok(())
    }

    fn start(&mut self, core: u8, words: &[u32]) -> Result<(), String> {
        let id = self.case_of(words).ok_or_else(|| format!("program not in the plan: {words:x?}"))?.id.clone();
        self.running = Some((id, core));
        self.rx_step = 0;
        Ok(())
    }

    fn push(&mut self, fifo: u8, word: u32) -> Result<(), String> {
        self.pushed.push((fifo, word));
        Ok(())
    }

    fn drain(&mut self, fifo: u8, timeout_ms: u32) -> Result<Vec<(u32, u32)>, String> {
        let (id, core) = self.running.clone().ok_or("drain with no core running")?;
        let clock = self.clock.clone().ok_or("drain before setup")?;
        let case = self.plan.case(&id, fifo).ok_or("drain from a FIFO the program does not use")?;
        let step = self.rx_step;
        self.rx_step += 1;
        self.ms += u64::from(timeout_ms);
        if self.silent.iter().any(|(s, c)| *s == id && *c == core) {
            return Ok(vec![]);
        }
        Ok(case.expected[&clock][step].iter().enumerate().map(|(i, w)| (*w, i as u32)).collect())
    }

    fn stop(&mut self, _core: u8) -> Result<(), String> {
        self.running = None;
        Ok(())
    }

    fn quantum_hz(&self, _core: u8) -> Option<u32> {
        self.report_hz.or_else(|| {
            let id = self.clock.as_ref()?;
            self.plan.clocks.iter().find(|c| &c.id == id).map(|c| c.hz)
        })
    }

    fn now_ms(&self) -> u64 { self.ms }

    fn host_event(&mut self, set: bool, mask: u32) -> Result<(), String> {
        let m = mask & EVENT_FREE_MASK;
        self.events = if set { self.events | m } else { self.events & !m };
        Ok(())
    }

    fn start_together(&mut self, qdiv: u32, programs: &[Vec<u32>]) -> Result<(), String> {
        if !self.plan.clocks.iter().any(|c| c.qdiv == qdiv) {
            return Err("divider not in the plan".into());
        }
        let (mut set, mut clear) = (0, 0);
        for p in programs {
            // `addi x28|x29, x0, mask`: the only programs event cases load.
            let w = *p.first().ok_or("empty program")?;
            match (w & 0x000f_ffff, w >> 20) {
                (0x00e13, m) => set |= m,
                (0x00e93, m) => clear |= m,
                _ => return Err(format!("not an event program: {w:#010x}")),
            }
        }
        self.events = (self.events | set) & !clear;
        Ok(())
    }

    fn stop_all(&mut self) -> Result<(), String> {
        self.running = None;
        Ok(())
    }

    fn event_status(&mut self) -> u32 { self.event_status.unwrap_or(self.events) }

    fn wait_ms(&mut self, ms: u32) { self.ms += u64::from(ms); }
}
