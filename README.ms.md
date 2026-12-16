<p align="center"><img src="docs/media/logo.svg" width="96" height="96" alt="Tanda bio-phantoms: hantu piksel"></p>

<h1 align="center">bio-phantoms</h1>

<p align="center"><i>Setiap capaian daftar hantu dalam BIO Baochip, dipetakan daripada RTL yang diterbitkan</i><br>
<a href="README.md">English</a> · <a href="https://youtu.be/3dqI3_gtPzY">▶ Video, 172.1 s</a> · <a href="https://aimanmalib.github.io/bio-phantoms/">Pemeriksa pelayar</a></p>

## Ringkasnya

Cip Baochip-1x ada blok BIO: empat teras kecil yang memetakan daftar x16 hingga x31 kepada FIFO, pemasa kuantum,
GPIO dan talian acara. Medan bit sesuatu arahan yang tidak sepatutnya membaca daftar tetap sampai ke fail daftar, dan
teras bertindak ke atasnya. Dokumentasi rasmi menamakan dua kes (BUG 1, BUG 2). RTL yang diterbitkan menunjukkan lebih
banyak lagi.

Contoh paling mudah: dalam C biasa, pemalar `0x00FF0000` menjadi `lui x11,0xff0`. Medan [19:15] perkataan itu ialah
30, iaitu daftar acara. Selepas topeng acara ditetapkan, teras berhenti di baris itu dan menunggu acara yang tidak
pernah diminta. Semakan rasmi selepas paut melaporkan PASS, tetapi pin LED tidak pernah naik dalam simulasi.
Baris himpunan biasa `li x9, 1000000` juga menjadi `lui x9,0xf4` (`0x000f44b7`), dengan medan [19:15] = 30.

Log papan awam pasukan lain bersetuju dengan peta RTL ini di mana sahaja log boleh dinilai: 2 rekod BIO sepadan dan 0 berbeza, dan
pemerhatian enjin cincang dua pasukan sepadan dalam 4 daripada 4 baris ([`docs/BIO-BOARDS.md`](docs/BIO-BOARDS.md),
[`docs/HASH-MAP.md`](docs/HASH-MAP.md)). Tiada papan saya digunakan.

## Apa yang ada dalam repo ini

- Peta lengkap kesan daftar hantu, dijana daripada sapuan RTL dengan Verilator (`docs/ERRATA-MAP.md`).
- Semakan formal terhad dengan SymbiYosys (`formal/`).
- Kaedah yang sama pada dua blok lagi: daftar acara dan FIFO antara hos dengan teras (`docs/EVENTS-MAP.md`,
  `docs/FIFO-MAP.md`).
- Enjin kunci awam dalam blok kripto, dijalankan daripada RTL yang diterbitkan: 17 operasi (GCD, tambah, tolak dan darab
  modulo, J0) memberi jawapan yang sama dengan Python setiap kali jam enjin berjalan. Papan dua pasukan lain (ukuran
  mereka, bukan kami) berhenti pada keadaan `0x71`; RTL berhenti di situ hanya bila jam enjin dihentikan. SDK
  pasukan ketiga menunjukkan punca yang mungkin: tetapan jam pada papan, bukan beza antara cip dengan RTL
  (`docs/PKE-STALL.md`).
- Teras Keccak enjin hash dalam blok kripto, juga daripada RTL yang diterbitkan: 258 keadaan memberi 25 lajur yang
  sama dengan spesifikasi FIPS 202. Pemerhatian dua pasukan lain pada papan mereka (lajur 0 `f1258f7940e1dde7`,
  kata tinggi dahulu, mod «SHA3» tanpa pelapik) sepadan dengan RTL (`docs/HASH-MAP.md`).
- Log papan awam pasukan lain yang menjalankan program BIO, dibandingkan dengan peta RTL kami (`docs/BIO-BOARDS.md`):
  papan mereka dan rekod mereka, bukan papan kami.
- Imej IR makro memori BIO yang diterbitkan menunjukkan satu port dan 32 bit data, sama seperti RTL
  (`docs/IRIS-CHECK.md`): imej mereka, bukan imej kami.
- Tampalan untuk alat semakan rasmi dan penulis semula C ke himpunan, dengan ujian (`upstream/patches/`).
- Kit ulang tayang untuk papan Dabao stok melalui konsol USB, tanpa tukar perisian tegar (`silicon/`).
  Saya tiada papan. [ArmstrongSubero](https://github.com/ArmstrongSubero), pengarang entri [Bao ECU](https://github.com/ArmstrongSubero/bao-ecu), menjalankan sembilan ujian kit pada Dabao mereka di kedua-dua pembahagi. Pada 14 Disember (bare metal) mereka melaporkan 16 daripada 18 bacaan sepadan RTL, t3 (H2) tersekat, tanpa log ([mesej](https://discord.com/channels/1443919088572432526/1562706331184402494/1581936804020621403), log telah diminta).
  Pada 15 Disember (Xous) mereka berkongsi log, kini dalam `silicon/results/`: 18 daripada 18 bacaan sepadan RTL merentas 2 larian, termasuk t3; BUG 1, BUG 2, H1 dan H2 berulang (BUG 2 dan H1 pada pembahagi genap sahaja). Sumber: [mesej mereka](https://discord.com/channels/1443919088572432526/1562706331184402494/1582259177546580011), "reported by the Bao ECU author on their board; not my board". Imej mereka dibina sendiri daripada xous-core dan melaporkan `v0.9.38`, di bawah lantai kit `v0.10.2`, jadi salinan `silicon/replay.py` mereka melangkau semakan versi dan menyemak konsol dengan probe `bio rx 0` (baris `firmware_note` setiap log); log disimpan bait demi bait seperti yang dikongsi. Terima kasih, Armstrong.
  Kit yang sama dalam satu zip, dengan imej Xous papan, ialah `bio-phantoms-KIT-EN.zip` pada keluaran 1.0.2.

Setiap angka dalam README bahasa Inggeris ada baris dalam `docs/MEASURED.md` bersama arahan yang menghasilkannya.

## Cuba sendiri

Perlu Docker, `make`, `git` dan Python `>= 3.11`:

```
git clone https://github.com/aimanmalib/bio-phantoms && cd bio-phantoms
make repro       # ulang kes yang diketahui pada RTL dalam imej bio-sim yang dipin
make demo        # bina satu fail C dengan tiga cara dan jalankan setiap satu dalam simulator
make test lint   # ujian unit dan semakan angka dokumen
```

`make demo` mengambil sumber hulu yang dipin sendiri (`make fetch`) sebelum membina.

Ada Dabao? [`silicon/run.sh`](silicon/) menyemaknya melalui konsol stok dalam dua hingga lima minit, masa yang dirancang oleh fail baca-dulu kit (55.8 s pada konsol palsu, yang menunggu setiap had masa bacaan seperti papan). Tiada perisian tegar ditulis, dan papan dalam pemuat but dikendalikan.

Cuba dalam pelayar tanpa Docker: `make web-serve`, buka alamat yang dicetak, tekan "Muat contoh" atau tampal keluaran
`objdump -d` (`web/`, dengan butang BM). Halaman itu memakai jadual yang sama dengan rujukan Python.

Butiran kaedah, had dan keputusan: [README.md](README.md) (bahasa Inggeris) dan `docs/METHOD.md`.

## Lesen

Apache-2.0 (`LICENSE`). Dibina di Malaysia oleh Aiman Malib untuk Dabao Open Hardware Hackathon.
