# BIO memory in a published IR image

Their image, the published RTL. No image of mine and no board of mine is involved.

The source of the image is bunnie's post "On Reading SRAMs in IR Images, and Establishing Bounds on Trust"
(bunnie's blog, 31 May 2026):
<https://www.bunniestudios.com/blog/2026/on-reading-srams-in-ir-images-and-establishing-bounds-on-trust/>.
The post shows an infrared image of one macro on the Baochip-1x and labels it `bioram1kx32` ("Macro A"). The
image is not copied here.

The RTL is baochip-1x at the pinned commit `750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5` (`config/upstream.toml`):

- `NUM_MACH = 4` BIO cores, each with `MEM_SIZE_WORDS = 32'h1000 / 4` words of 32 bits
  ([bio_bdma.sv#L160-L164](https://github.com/baochip/baochip-1x/blob/750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5/rtl/modules/bio_bdma/rtl/bio_bdma.sv#L160-L164)).
- Each core instantiates one `Ram_1rw_s` with `ramname("RAM_SP_1024_32")`, inside a loop over `NUM_MACH`
  ([bio_bdma.sv#L1704](https://github.com/baochip/baochip-1x/blob/750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5/rtl/modules/bio_bdma/rtl/bio_bdma.sv#L1704),
  [#L1781-L1789](https://github.com/baochip/baochip-1x/blob/750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5/rtl/modules/bio_bdma/rtl/bio_bdma.sv#L1781-L1789)).
- That name selects the macro `bioram1kx32`, a single-port RAM
  ([ram_1rw_s.sv#L249-L250](https://github.com/baochip/baochip-1x/blob/750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5/rtl/modules/bio_bdma/rtl/ram_1rw_s.sv#L249-L250));
  its simulation model has a 10-bit address and a 32-bit data port
  ([bioram1kx32.v#L1-L8](https://github.com/baochip/baochip-1x/blob/750f0e844bfd0a1bb238aa40c99ee1949e3f7ed5/verilate/sim_support/bioram1kx32.v#L1-L8)).

So the RTL has 4 BIO memory macros of 1024 x 32 bits, single port, 4 KiB each and 16 KiB in all.

| Property | Published RTL | Their image, as the post reads it | Result |
|---|---|---|---|
| Ports | single port (`Ram_1rw_s`) | one address decoder spine, read as single port | matches |
| Data width | 32 bits | data drivers and sense amps 2 x 16 bits | matches |
| Depth | 1024 words | rows are below the image resolution; the post takes 1024 from the RTL | cannot be judged from the image |
| Number of BIO macros | 4 | the post shows one macro and does not count them | cannot be judged from the post |

The post states in general terms that the number of RAM blocks on the die lines up with the source code. It does
not give a count for the BIO macros, so the last row stays open.

Read on 2026-12-14 (UTC); the RTL lines were read with `gh api` at the pinned commit.
