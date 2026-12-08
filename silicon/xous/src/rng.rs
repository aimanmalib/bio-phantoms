//! The seed and the word generator. The board takes the seed from the chip's TRNG;
//! the words come from SplitMix64 on that seed, so a host can redraw them.

/// Source of the run seed.
pub trait Entropy {
    fn seed(&mut self) -> u64;
    /// Name written to the result file ("trng" on the board).
    fn source(&self) -> &'static str;
}

/// A seed given on the command line (host runs and redraws).
pub struct FixedSeed(pub u64);

impl Entropy for FixedSeed {
    fn seed(&mut self) -> u64 { self.0 }

    fn source(&self) -> &'static str { "fixed" }
}

/// SplitMix64 (Steele, Lea and Flood 2014).
pub struct SplitMix64(u64);

impl SplitMix64 {
    pub fn new(seed: u64) -> Self { SplitMix64(seed) }

    pub fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }

    pub fn next_u32(&mut self) -> u32 { (self.next_u64() >> 32) as u32 }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splitmix_reference_values() {
        // First outputs for seed 0 from the reference implementation.
        let mut r = SplitMix64::new(0);
        assert_eq!(r.next_u64(), 0xe220a8397b1dcdaf);
        assert_eq!(r.next_u64(), 0x6e789e6aa1b965f4);
    }
}
