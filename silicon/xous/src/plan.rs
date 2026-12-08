//! Reader for `plan.txt` (written by `tools/xous_plan.py`; the format is one entry
//! per line, a keyword followed by space-separated values).

use std::collections::BTreeMap;

pub const SCHEMA: &str = "bio-phantoms.xous-plan.v1";

#[derive(Clone, Debug, PartialEq)]
pub enum Step {
    Rx,
    Tx,
}

#[derive(Clone, Debug)]
pub struct Clock {
    pub id: String,
    pub hz: u32,
    pub qdiv: u32,
}

/// One FIFO level trigger, as `BioLoader::new` sets it for FIFO0 on the console.
#[derive(Clone, Debug, PartialEq)]
pub struct Trigger {
    pub fifo: u8,
    pub slot: u8,
    pub level: u8,
    pub lt: bool,
    pub gt: bool,
    pub eq: bool,
}

/// A board test moved to one FIFO, with the words the RTL gives for each clock.
#[derive(Clone, Debug)]
pub struct Case {
    pub id: String,
    pub fifo: u8,
    pub steps: Vec<Step>,
    pub words: Vec<u32>,
    /// Clock id -> one list of FIFO words per `rx` step.
    pub expected: BTreeMap<String, Vec<Vec<u32>>>,
}

/// A predicate clause run with TRNG-filled words in a case's program.
#[derive(Clone, Debug)]
pub struct Clause {
    pub label: String,
    pub fifo: u8,
    pub case: String,
    pub slot: usize,
    pub fixed: u32,
    pub free: u32,
}

/// Free event bits [23:0] a value may have: 1 where `may1`, 0 where `may0`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Permitted {
    pub may1: u32,
    pub may0: u32,
}

impl Permitted {
    pub fn allows(&self, value: u32) -> bool {
        let v = value & EVENT_FREE_MASK;
        v & !self.may1 == 0 && !v & EVENT_FREE_MASK & !self.may0 == 0
    }
}

/// Event register bits [23:0], the ones hosts and cores can set and clear.
pub const EVENT_FREE_MASK: u32 = 0x00ff_ffff;

/// An event register case: one program per core, all started together, and the
/// free event bits the specification permits afterwards.
#[derive(Clone, Debug)]
pub struct EventCase {
    pub id: String,
    pub start: u32,
    pub programs: Vec<Vec<u32>>,
    /// Permitted when every concurrent write applies.
    pub merge: Permitted,
    /// Permitted when any one writer's mask may be the one that takes effect.
    pub one: Permitted,
}

#[derive(Clone, Debug, Default)]
pub struct Plan {
    pub expected_sha256: String,
    pub rtl: Vec<(String, String)>,
    pub min_firmware: String,
    pub sentinel: u32,
    pub rx_timeout_ms: u32,
    /// Seconds the board app waits after boot before it starts.
    pub start_delay_s: u32,
    /// Seconds between the board app's copies of the result file.
    pub print_every_s: u32,
    pub words_per_clause: u32,
    pub cores: Vec<u8>,
    pub fifos: Vec<u8>,
    pub clocks: Vec<Clock>,
    pub triggers: Vec<Trigger>,
    pub cases: Vec<Case>,
    pub clauses: Vec<Clause>,
    pub skipped: Vec<String>,
    pub event_repeats: u32,
    pub event_wait_ms: u32,
    pub events: Vec<EventCase>,
}

impl Plan {
    pub fn case(&self, id: &str, fifo: u8) -> Option<&Case> {
        self.cases.iter().find(|c| c.id == id && c.fifo == fifo)
    }

    pub fn triggers_for(&self, fifo: u8) -> Vec<Trigger> {
        self.triggers.iter().filter(|t| t.fifo == fifo).cloned().collect()
    }
}

fn num(s: &str) -> Result<u32, String> {
    let r = match s.strip_prefix("0x").or_else(|| s.strip_prefix("0X")) {
        Some(h) => u32::from_str_radix(h, 16),
        None => s.parse::<u32>(),
    };
    r.map_err(|_| format!("not a number: {s}"))
}

fn small(s: &str) -> Result<u8, String> { u8::try_from(num(s)?).map_err(|_| format!("out of range: {s}")) }

fn kv<'a>(parts: &[&'a str], key: &str) -> Result<&'a str, String> {
    parts
        .iter()
        .find_map(|p| p.strip_prefix(key).and_then(|r| r.strip_prefix('=')))
        .ok_or_else(|| format!("missing {key}="))
}

fn reads(s: &str) -> Result<Vec<Vec<u32>>, String> {
    s.split('|')
        .map(|g| if g == "-" { Ok(vec![]) } else { g.split(',').map(num).collect() })
        .collect()
}

fn permitted(s: &str) -> Result<Permitted, String> {
    let (a, b) = s.split_once(':').ok_or_else(|| format!("not may1:may0: {s}"))?;
    Ok(Permitted { may1: num(a)?, may0: num(b)? })
}

fn flag(parts: &[&str], key: &str) -> Result<bool, String> { Ok(num(kv(parts, key)?)? != 0) }

/// Parse the text of a plan file. Errors name the line.
pub fn parse(text: &str) -> Result<Plan, String> {
    let mut p = Plan::default();
    let mut schema = false;
    for (n, line) in text.lines().enumerate() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let parts: Vec<&str> = line.split_whitespace().collect();
        let at = |e: String| format!("plan line {}: {e}", n + 1);
        let arg = |i: usize| parts.get(i).copied().ok_or_else(|| at("too few values".into()));
        match parts[0] {
            "schema" => {
                if arg(1)? != SCHEMA {
                    return Err(at(format!("schema {} is not {SCHEMA}", arg(1)?)));
                }
                schema = true;
            }
            "expected_sha256" => p.expected_sha256 = arg(1)?.to_string(),
            "rtl" => p.rtl.push((arg(1)?.to_string(), arg(2)?.to_string())),
            "min_firmware" => p.min_firmware = arg(1)?.to_string(),
            "sentinel" => p.sentinel = num(arg(1)?).map_err(at)?,
            "rx_timeout_ms" => p.rx_timeout_ms = num(arg(1)?).map_err(at)?,
            "start_delay_s" => p.start_delay_s = num(arg(1)?).map_err(at)?,
            "print_every_s" => p.print_every_s = num(arg(1)?).map_err(at)?,
            "words_per_clause" => p.words_per_clause = num(arg(1)?).map_err(at)?,
            "cores" => p.cores = parts[1..].iter().map(|s| small(s)).collect::<Result<_, _>>().map_err(at)?,
            "fifos" => p.fifos = parts[1..].iter().map(|s| small(s)).collect::<Result<_, _>>().map_err(at)?,
            "clock" => p.clocks.push(Clock {
                id: arg(1)?.to_string(),
                hz: num(arg(2)?).map_err(at)?,
                qdiv: num(arg(3)?).map_err(at)?,
            }),
            "trigger" => p.triggers.push(Trigger {
                fifo: small(arg(1)?).map_err(at)?,
                slot: small(arg(2)?).map_err(at)?,
                level: small(arg(3)?).map_err(at)?,
                lt: flag(&parts, "lt").map_err(at)?,
                gt: flag(&parts, "gt").map_err(at)?,
                eq: flag(&parts, "eq").map_err(at)?,
            }),
            "case" => {
                let steps = kv(&parts, "steps")
                    .map_err(at)?
                    .split(',')
                    .map(|s| match s {
                        "rx" => Ok(Step::Rx),
                        "tx" => Ok(Step::Tx),
                        _ => Err(at(format!("unknown step {s}"))),
                    })
                    .collect::<Result<Vec<_>, _>>()?;
                let words = kv(&parts, "words").map_err(at)?.split(',').map(num).collect::<Result<_, _>>().map_err(at)?;
                let mut expected = BTreeMap::new();
                for c in &p.clocks {
                    let r = reads(kv(&parts, &c.id).map_err(at)?).map_err(at)?;
                    if r.len() != steps.iter().filter(|s| **s == Step::Rx).count() {
                        return Err(at(format!("clock {}: one word list per rx step", c.id)));
                    }
                    expected.insert(c.id.clone(), r);
                }
                p.cases.push(Case { id: arg(1)?.to_string(), fifo: small(arg(2)?).map_err(at)?, steps, words, expected });
            }
            "clause" => {
                let c = Clause {
                    label: arg(1)?.to_string(),
                    fifo: small(arg(2)?).map_err(at)?,
                    case: kv(&parts, "case").map_err(at)?.to_string(),
                    slot: num(kv(&parts, "slot").map_err(at)?).map_err(at)? as usize,
                    fixed: num(kv(&parts, "fixed").map_err(at)?).map_err(at)?,
                    free: num(kv(&parts, "free").map_err(at)?).map_err(at)?,
                };
                let case = p.case(&c.case, c.fifo).ok_or_else(|| at(format!("no case {} for FIFO {}", c.case, c.fifo)))?;
                if c.slot >= case.words.len() || c.fixed & c.free != 0 {
                    return Err(at("slot outside the program or fixed bits overlap free bits".into()));
                }
                p.clauses.push(c);
            }
            "skip" => p.skipped.push(arg(1)?.to_string()),
            "event_repeats" => p.event_repeats = num(arg(1)?).map_err(at)?,
            "event_wait_ms" => p.event_wait_ms = num(arg(1)?).map_err(at)?,
            "event" => {
                let programs = kv(&parts, "programs")
                    .map_err(at)?
                    .split('|')
                    .map(|g| g.split(',').map(num).collect::<Result<Vec<_>, _>>())
                    .collect::<Result<Vec<_>, _>>()
                    .map_err(at)?;
                if programs.len() != p.cores.len() {
                    return Err(at("one program per core".into()));
                }
                p.events.push(EventCase {
                    id: arg(1)?.to_string(),
                    start: num(kv(&parts, "start").map_err(at)?).map_err(at)?,
                    programs,
                    merge: permitted(kv(&parts, "merge").map_err(at)?).map_err(at)?,
                    one: permitted(kv(&parts, "one").map_err(at)?).map_err(at)?,
                });
            }
            other => return Err(at(format!("unknown entry {other}"))),
        }
    }
    if !schema {
        return Err(format!("no schema line (expected {SCHEMA})"));
    }
    Ok(p)
}

#[cfg(test)]
mod tests {
    use super::*;

    pub const PLAN: &str = include_str!("../plan.txt");

    #[test]
    fn repository_plan_parses() {
        let p = parse(PLAN).unwrap();
        assert_eq!(p.cores.len(), 4);
        assert_eq!(p.fifos.len(), 4);
        assert!(!p.clocks.is_empty());
        // Every case is there once per FIFO, and every clause points at a case.
        let ids: std::collections::BTreeSet<_> = p.cases.iter().map(|c| c.id.clone()).collect();
        assert_eq!(p.cases.len(), ids.len() * p.fifos.len());
        for c in &p.clauses {
            assert!(p.case(&c.case, c.fifo).is_some());
        }
        assert_eq!(p.triggers_for(3).len(), p.triggers.len() / p.fifos.len());
        // Event cases: one program per core, and the merged value is always permitted
        // when one writer's mask may be the one that takes effect.
        assert!(!p.events.is_empty() && p.event_repeats > 0);
        for e in &p.events {
            assert_eq!(e.programs.len(), p.cores.len());
            assert!(e.merge.may1 & !e.one.may1 == 0 && e.merge.may0 & !e.one.may0 == 0);
        }
    }

    #[test]
    fn permitted_values_follow_both_masks() {
        let p = Permitted { may1: 0x00000f, may0: 0xfffff0 };
        assert!(p.allows(0x0f) && p.allows(0xff00_000f));
        assert!(!p.allows(0x0e) && !p.allows(0x1f));
        let any4 = Permitted { may1: 0x00000f, may0: 0xffffff };
        assert!(any4.allows(0x1) && any4.allows(0x0) && !any4.allows(0x10));
    }

    #[test]
    fn rejects_other_schema_and_bad_lines() {
        assert!(parse("schema other.v9\n").is_err());
        assert!(parse("cores 0\n").unwrap_err().contains("schema"));
        let bad = format!("schema {SCHEMA}\nclock odd 1 0x1\ncase t 0 steps=rx words=0x1 odd=0x1|0x2\n");
        assert!(parse(&bad).unwrap_err().contains("one word list per rx step"));
        let bad = format!("schema {SCHEMA}\nwhat 1\n");
        assert!(parse(&bad).unwrap_err().contains("line 2"));
        let bad = format!("schema {SCHEMA}\ncores 0 1\nevent e start=0 programs=0x13,0x6f merge=0:0 one=0:0\n");
        assert!(parse(&bad).unwrap_err().contains("one program per core"));
    }
}
