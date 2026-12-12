#!/usr/bin/env python3
"""
st7796s.py - Model Kontroler TFT-LCD Sitronix ST7796S berdasarkan Datasheet Resmi V1.0 (2014/11)

Sumber spesifikasi datasheet Sitronix ST7796S V1.0:
  - Bab 1 & 2     : Resolusi 320(H) x 480(V) RGB, GRAM 320 x 480 x 18-bit (2.764.800 bit),
                    format piksel 16-bit RGB565 (65K), 18-bit RGB666 (262K), 24-bit RGB888 (16M).
  - Bab 6.1 & 6.2 : Pin daya (VDDI, VDDA, AGND, DGND) & pin antarmuka 4-Line SPI
                    (IM[2:0]=111b: CSX, DCX, SCL/WRX, SDA/SDI, SDO/DOUT, RESET aktif rendah).
  - Bab 7.2 & 7.3 : Tegangan operasi VDD/VDDA 2,5-3,3 V, VDDI 1,65-3,3 V (VDDI <= VDD),
                    suhu -30..+85 C, konsumsi IC Normal 12 mA typ / 16 mA maks, Standby 25 uA typ.
  - Bab 7.4.3 & 8.4.2 : Protokol 4-Line SPI (DCX=0 perintah, DCX=1 parameter/data RAM,
                    CSX=1 mengabaikan SCL/SDA, TSCYCW >= 66 ns, TSCYCR >= 150 ns).
  - Bab 9.1 - 9.3 : Command Table 1 (00h..DCh) & Command Table 2 (B0h..FBh) dengan mekanisme
                    kunci CSCON (F0h: C3h/96h buka, 3Ch/69h tutup) dan RDID4 (D3h -> 77h, 96h).
  - Bab 10.1-10.7 : Organisasi GRAM 320x480, pemetaan MADCTL (MY, MX, MV, ML, RGB, MH),
                    CASET/RASET/RAMWR/WRMEMC, Partial Mode (PTLAR/PTLON), Vertical Scroll
                    (VSCRDEF/VSCSAD), Display Inversion (INVON), dan Idle Mode 8-warna (IDMON).
  - Bab 11.1-11.4 : 6 level daya (Power Off, Sleep In, Normal/Partial x Idle Off/On).
"""

import binascii
import struct
import zlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ==================== Konstanta Kode Perintah Datasheet Bab 9 ====================

# Command Table 1 (Bab 9.1 & 9.2)
CMD_NOP       = 0x00  # No Operation
CMD_SWRESET   = 0x01  # Software Reset
CMD_RDDID     = 0x04  # Read Display ID (24-bit: ID1, ID2, ID3)
CMD_RDDST     = 0x09  # Read Display Status (32-bit)
CMD_RDDPM     = 0x0A  # Read Display Power Mode (8-bit)
CMD_RDDMADCTL = 0x0B  # Read Display MADCTL (8-bit)
CMD_RDDCOLMOD = 0x0C  # Read Display Pixel Format (8-bit)
CMD_RDDIM     = 0x0D  # Read Display Image Mode (8-bit)
CMD_RDDSM     = 0x0E  # Read Display Signal Mode (8-bit)
CMD_RDDSDR    = 0x0F  # Read Display Self-Diagnostic Result (8-bit)
CMD_SLPIN     = 0x10  # Sleep In
CMD_SLPOUT    = 0x11  # Sleep Out
CMD_PTLON     = 0x12  # Partial Display Mode On
CMD_NORON     = 0x13  # Normal Display Mode On
CMD_INVOFF    = 0x20  # Display Inversion Off
CMD_INVON     = 0x21  # Display Inversion On
CMD_DISPOFF   = 0x28  # Display Off
CMD_DISPON    = 0x29  # Display On
CMD_CASET     = 0x2A  # Column Address Set (XS[15:0], XE[15:0])
CMD_RASET     = 0x2B  # Row Address Set (YS[15:0], YE[15:0])
CMD_RAMWR     = 0x2C  # Memory Write
CMD_RAMRD     = 0x2E  # Memory Read
CMD_PTLAR     = 0x30  # Partial Area (PSL[15:0], PEL[15:0])
CMD_VSCRDEF   = 0x33  # Vertical Scrolling Definition (TFA, VSA, BFA)
CMD_TEOFF     = 0x34  # Tearing Effect Line Off
CMD_TEON      = 0x35  # Tearing Effect Line On
CMD_MADCTL    = 0x36  # Memory Data Access Control (MY MX MV ML RGB MH 0 0)
CMD_VSCSAD    = 0x37  # Vertical Scroll Start Address of RAM
CMD_IDMOFF    = 0x38  # Idle Mode Off
CMD_IDMON     = 0x39  # Idle Mode On (8-color mode)
CMD_COLMOD    = 0x3A  # Interface Pixel Format (55h=16-bit, 66h=18-bit, 77h=24-bit)
CMD_WRMEMC    = 0x3C  # Write Memory Continue
CMD_RDMEMC    = 0x3E  # Read Memory Continue
CMD_STE       = 0x44  # Set Tear Scanline
CMD_GSCAN     = 0x45  # Get Scanline
CMD_WRDISBV   = 0x51  # Write Display Brightness
CMD_RDDISBV   = 0x52  # Read Display Brightness Value
CMD_WRCTRLD   = 0x53  # Write CTRL Display (BCTRL, DD, BL)
CMD_RDCTRLD   = 0x54  # Read CTRL Display
CMD_WRCABC    = 0x55  # Write Content Adaptive Brightness Control
CMD_RDCABC    = 0x56  # Read CABC
CMD_WRCABCMB  = 0x5E  # Write CABC Minimum Brightness
CMD_RDCABCMB  = 0x5F  # Read CABC Minimum Brightness
CMD_RDID1     = 0xDA  # Read ID1 (Manufacturer ID)
CMD_RDID2     = 0xDB  # Read ID2 (Module/Driver Version ID)
CMD_RDID3     = 0xDC  # Read ID3 (Module/Driver ID)

# Command Table 2 (Bab 9.3 - dikontrol oleh CSCON F0h)
CMD_IFMODE    = 0xB0  # Interface Mode Control
CMD_FRMCTR1   = 0xB1  # Frame Rate Control (Normal Mode)
CMD_FRMCTR2   = 0xB2  # Frame Rate Control 2 (Idle Mode)
CMD_FRMCTR3   = 0xB3  # Frame Rate Control 3 (Partial Mode)
CMD_DIC       = 0xB4  # Display Inversion Control (DINV[1:0])
CMD_BPC       = 0xB5  # Blanking Porch Control (VFP, VBP, HBP)
CMD_DFC       = 0xB6  # Display Function Control
CMD_EM        = 0xB7  # Entry Mode Set (EPF, DSTB, GON, DTE)
CMD_PWR1      = 0xC0  # Power Control 1 (AVDD, AVCL, VGHS, VGLS)
CMD_PWR2      = 0xC1  # Power Control 2 (VRH)
CMD_PWR3      = 0xC2  # Power Control 3 (SOP, GOP)
CMD_VCMPCTL   = 0xC5  # VCOM Control (VCMP[5:0])
CMD_VCMOFS    = 0xC6  # VCOM Offset Register
CMD_RDID4     = 0xD3  # Read ID4 -> 0x00, 0x77, 0x96 (kode IC ST7796S)
CMD_PGC       = 0xE0  # Positive Gamma Control (14 byte)
CMD_NGC       = 0xE1  # Negative Gamma Control (14 byte)
CMD_DOCA      = 0xE8  # Display Output Ctrl Adjust (8 byte)
CMD_CSCON     = 0xF0  # Command Set Control (C3h/96h enable, 3Ch/69h disable)
CMD_SPIRC     = 0xFB  # SPI Read Control

# Bit MADCTL (36h - Bab 9.2.28)
MADCTL_MY  = 0x80  # Row Address Order (1=bawah ke atas)
MADCTL_MX  = 0x40  # Column Address Order (1=kanan ke kiri)
MADCTL_MV  = 0x20  # Row/Column Exchange (1=lanskap 480x320)
MADCTL_ML  = 0x10  # Vertical Refresh Order
MADCTL_BGR = 0x08  # Color Filter Order (0=RGB, 1=BGR)
MADCTL_MH  = 0x04  # Horizontal Refresh Order

# Command Table 2 yang memerlukan CSCON terbuka
_CMD2_SET = {
    CMD_IFMODE, CMD_FRMCTR1, CMD_FRMCTR2, CMD_FRMCTR3,
    CMD_DIC, CMD_BPC, CMD_DFC, CMD_EM,
    CMD_PWR1, CMD_PWR2, CMD_PWR3, CMD_VCMPCTL, CMD_VCMOFS,
    CMD_PGC, CMD_NGC, CMD_DOCA, CMD_SPIRC,
}


def rgb888_to_rgb565(r: int, g: int, b: int) -> int:
    """Konversi RGB888 (0..255) ke 16-bit RGB565 sesuai Bab 8.4.2.3 (3Ah=05h/55h)."""
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | ((b & 0xF8) >> 3)


def rgb565_to_rgb888(val16: int) -> Tuple[int, int, int]:
    """Konversi 16-bit RGB565 ke RGB888 dengan ekspansi bit penuh (lookup 16->18->24 bit)."""
    r5 = (val16 >> 11) & 0x1F
    g6 = (val16 >> 5) & 0x3F
    b5 = val16 & 0x1F
    r = (r5 << 3) | (r5 >> 2)
    g = (g6 << 2) | (g6 >> 4)
    b = (b5 << 3) | (b5 >> 2)
    return (r, g, b)


@dataclass(frozen=True)
class ST7796SSpec:
    """Spesifikasi perangkat keras Sitronix ST7796S (Datasheet V1.0, 2014/11)."""
    model: str = "ST7796S"
    manufacturer: str = "Sitronix Technology Corporation"
    datasheet_ref: str = "ST7796S Datasheet Version V1.0 (2014/11)"
    native_width: int = 320
    native_height: int = 480
    gram_bits_per_pixel: int = 18
    source_lines: int = 960
    gate_lines: int = 480

    # Karakteristik DC (Bab 7.2.2)
    vdd_min_v: float = 2.5
    vdd_typ_v: float = 2.75
    vdd_max_v: float = 3.3
    vddi_min_v: float = 1.65
    vddi_max_v: float = 3.3
    temp_min_c: float = -30.0
    temp_max_c: float = 85.0

    # Konsumsi arus IC ST7796S (Bab 7.3, tidak termasuk lampu latar LED modul)
    idd_normal_typ_ma: float = 12.0
    idd_normal_max_ma: float = 16.0
    idd_standby_typ_ma: float = 0.025
    backlight_typ_ma: float = 120.0  # Modul TFT 3,5" / 4,0" umum pada rel 5 V

    # Karakteristik AC 4-Line SPI (Bab 7.4.3)
    spi_write_cycle_min_ns: float = 66.0   # ~15,15 MHz spesifikasi datasheet
    spi_read_cycle_min_ns: float = 150.0   # ~6,67 MHz spesifikasi datasheet

    # Kode silikon ST7796S (Bab 9.3.17 RDID4 D3h)
    ic_id4_hi: int = 0x77
    ic_id4_lo: int = 0x96

    # Pin standar modul TFT 4-Line SPI (IM[2:0] = 111b, Bab 6.2 & 8.4.2)
    module_pins: Dict[str, str] = field(default_factory=lambda: {
        "VCC":  "Catu modul (3,3 V atau 5 V via LDO 3,3 V internal modul)",
        "GND":  "Ground sistem (AGND + DGND)",
        "CS":   "CSX - Chip Select aktif rendah (LOW=aktif, HIGH=abaikan SCL/SDA)",
        "RST":  "RESET - Reset perangkat keras aktif rendah",
        "DC":   "DCX (RS) - 0=Perintah (Command), 1=Parameter / Data GRAM",
        "MOSI": "SDA/SDI - Input data serial SPI (dilatch pada rising edge SCL)",
        "SCK":  "SCL/WRX - Clock serial SPI",
        "LED":  "Kontrol lampu latar LED (HIGH=nyala, LOW=mati)",
        "MISO": "SDO/DOUT - Output baca SPI opsional (tidak wajib untuk mode tulis)",
    })


ST7796S_SPEC = ST7796SSpec()


class ST7796SDisplay:
    """
    Emulator tingkat register & GRAM untuk Sitronix ST7796S (4-Line SPI).

    Menjalankan urutan perintah asli dari firmware ESP32 (TFT_eSPI / LovyanGFX /
    esp_lcd / SPI langsung) serta menyimpan piksel nyata di framebuffer 320x480.
    """

    def __init__(
        self,
        spec: ST7796SSpec = ST7796S_SPEC,
        id1: int = 0x00,
        id2: int = 0x00,
        id3: int = 0x00,
    ):
        self.spec = spec
        self.id1 = id1 & 0xFF
        self.id2 = id2 & 0xFF
        self.id3 = id3 & 0xFF

        # Status catu daya & pin fisik
        self.vdd_v: float = 3.3
        self.vddi_v: float = 3.3
        self.backlight_on: bool = True
        self.reset_n: int = 1      # 1=normal, 0=sedang direset (RESET aktif rendah)
        self.cs_n: int = 1         # 1=idle, 0=dipilih (CSX aktif rendah)

        # Framebuffer GRAM fisik 320(W) x 480(H) x 3 byte (R, G, B)
        self.gram = bytearray(self.spec.native_width * self.spec.native_height * 3)

        # Register internal ST7796S
        self.sleep_out: bool = False
        self.display_on: bool = False
        self.normal_mode: bool = True
        self.partial_mode: bool = False
        self.idle_mode: bool = False
        self.inversion_on: bool = False
        self.tearing_on: bool = False
        self.tearing_mode: int = 0
        self.tear_scanline: int = 0

        self.madctl: int = 0x00
        self.colmod: int = 0x06    # Default Power-On / H/W Reset: 18-bit/pixel (Bab 9.2.8)
        self.brightness: int = 0x00
        self.ctrl_display: int = 0x00
        self.cabc_mode: int = 0x00
        self.cabc_min_brightness: int = 0x00

        # Jendela alamat aktif (CASET / RASET) & pointer tulis/baca
        self.xs: int = 0
        self.xe: int = self.spec.native_width - 1   # 0x013F (319)
        self.ys: int = 0
        self.ye: int = self.spec.native_height - 1  # 0x01DF (479)
        self._cur_x: int = 0
        self._cur_y: int = 0

        # Partial area (30h) & Vertical Scroll (33h / 37h)
        self.ptl_start: int = 0
        self.ptl_end: int = self.spec.native_height - 1
        self.vscr_tfa: int = 0
        self.vscr_vsa: int = self.spec.native_height
        self.vscr_bfa: int = 0
        self.vscr_start: int = 0

        # Command Table 2 lock (CSCON F0h: Part I=C3h, Part II=96h - Bab 9.3.23)
        self.cmd2_part1_enabled: bool = False
        self.cmd2_part2_enabled: bool = False
        self.cmd2_regs: Dict[int, bytes] = {
            CMD_IFMODE:  bytes([0x00]),
            CMD_FRMCTR1: bytes([0xA0, 0x10]),
            CMD_FRMCTR2: bytes([0x00, 0x10]),
            CMD_FRMCTR3: bytes([0x00, 0x10]),
            CMD_DIC:     bytes([0x01]),
            CMD_BPC:     bytes([0x02, 0x02, 0x00, 0x04]),
            CMD_DFC:     bytes([0x80, 0x02, 0x3B]),
            CMD_EM:      bytes([0x06]),
            CMD_PWR1:    bytes([0x80, 0x25]),
            CMD_PWR2:    bytes([0x13]),
            CMD_VCMPCTL: bytes([0x1C]),
            CMD_VCMOFS:  bytes([0x00]),
            CMD_DOCA:    bytes([0x40, 0x8A, 0x00, 0x00, 0x25, 0x0A, 0x38, 0x33]),
        }

        # State parser paket SPI
        self._active_cmd: int = CMD_NOP
        self._param_buf = bytearray()
        self._pixel_buf = bytearray()

        # Statistik diagnostik
        self.cmd_count: int = 0
        self.pixel_write_count: int = 0
        self.frame_revision: int = 0

    # ==================== Daya & Reset (Bab 7.2.2 & 11.2) ====================

    def is_powered(self) -> bool:
        """Memeriksa apakah VDD & VDDI berada dalam rentang operasi datasheet."""
        return (
            self.spec.vdd_min_v <= self.vdd_v <= self.spec.vdd_max_v + 0.15
            and self.spec.vddi_min_v <= self.vddi_v <= self.vdd_v + 0.15
        )

    def set_power(self, vdd_v: float = 3.3, vddi_v: float = 3.3, backlight_on: bool = True):
        was_powered = self.is_powered()
        self.vdd_v = float(vdd_v)
        self.vddi_v = float(vddi_v)
        self.backlight_on = bool(backlight_on)
        if not self.is_powered():
            # Power Off Mode (Bab 11.1 & 11.3): layar kosong
            self.sleep_out = False
            self.display_on = False
        elif not was_powered:
            self.hw_reset()

    def set_reset_pin(self, level: int):
        """Pin RESET aktif rendah (0 = tahan reset, transisi 0->1 melepas reset)."""
        prev = self.reset_n
        self.reset_n = 1 if level else 0
        if self.reset_n == 0 or (prev == 0 and self.reset_n == 1):
            self.hw_reset()

    def hw_reset(self):
        """Hardware Reset sesuai kolom Default H/W Reset pada Bab 9.2."""
        self.sleep_out = False
        self.display_on = False
        self.normal_mode = True
        self.partial_mode = False
        self.idle_mode = False
        self.inversion_on = False
        self.tearing_on = False
        self.tearing_mode = 0
        self.tear_scanline = 0
        self.madctl = 0x00
        self.colmod = 0x06  # 18-bit/pixel default H/W Reset
        self.brightness = 0x00
        self.ctrl_display = 0x00
        self.cabc_mode = 0x00
        self.cabc_min_brightness = 0x00
        self.xs = 0
        self.xe = self.spec.native_width - 1
        self.ys = 0
        self.ye = self.spec.native_height - 1
        self._cur_x = 0
        self._cur_y = 0
        self.ptl_start = 0
        self.ptl_end = self.spec.native_height - 1
        self.vscr_tfa = 0
        self.vscr_vsa = self.spec.native_height
        self.vscr_bfa = 0
        self.vscr_start = 0
        self.cmd2_part1_enabled = False
        self.cmd2_part2_enabled = False
        self._active_cmd = CMD_NOP
        self._param_buf.clear()
        self._pixel_buf.clear()
        self.frame_revision += 1

    def sw_reset(self):
        """Software Reset (01h - Bab 9.2.2): MADCTL, COLMOD, dan GRAM tidak dihapus."""
        self.sleep_out = False
        self.display_on = False
        self.normal_mode = True
        self.partial_mode = False
        self.idle_mode = False
        self.inversion_on = False
        self.tearing_on = False
        self.brightness = 0x00
        self.ctrl_display = 0x00
        self.cabc_mode = 0x00
        self.cabc_min_brightness = 0x00
        self.xs = 0
        self.ys = 0
        # Bab 9.2.20 & 9.2.21: S/W Reset mengikuti bit MV pada MADCTL
        if self.madctl & MADCTL_MV:
            self.xe = self.spec.native_height - 1
            self.ye = self.spec.native_width - 1
        else:
            self.xe = self.spec.native_width - 1
            self.ye = self.spec.native_height - 1
        self._cur_x = 0
        self._cur_y = 0
        self.vscr_tfa = 0
        self.vscr_vsa = self.spec.native_height
        self.vscr_bfa = 0
        self.vscr_start = 0
        self._pixel_buf.clear()
        self.frame_revision += 1

    # ==================== Dimensi Logis & Pemetaan Alamat ====================

    @property
    def width(self) -> int:
        """Lebar logis sesuai bit MV (Row/Column Exchange) pada MADCTL (36h)."""
        return self.spec.native_height if (self.madctl & MADCTL_MV) else self.spec.native_width

    @property
    def height(self) -> int:
        """Tinggi logis sesuai bit MV pada MADCTL (36h)."""
        return self.spec.native_width if (self.madctl & MADCTL_MV) else self.spec.native_height

    @property
    def bits_per_pixel(self) -> int:
        """Format warna antarmuka kontrol dari bit D2:D0 pada COLMOD (3Ah)."""
        fmt = self.colmod & 0x07
        if fmt == 0x05:
            return 16  # RGB565 (65K warna)
        if fmt == 0x07:
            return 24  # RGB888 (16M warna)
        return 18      # Default 110b = RGB666 (262K warna, 3 byte/piksel pada 4-SPI)

    def _logical_to_gram_xy(self, lx: int, ly: int) -> Tuple[int, int]:
        """Memetakan koordinat logis (lx, ly) ke alamat GRAM fisik (0..319, 0..479) sesuai Bab 10.2."""
        mv = bool(self.madctl & MADCTL_MV)
        mx = bool(self.madctl & MADCTL_MX)
        my = bool(self.madctl & MADCTL_MY)

        if mv:
            gx = ly
            gy = lx
        else:
            gx = lx
            gy = ly

        if mx:
            gx = (self.spec.native_width - 1) - gx
        if my:
            gy = (self.spec.native_height - 1) - gy

        gx = max(0, min(self.spec.native_width - 1, gx))
        gy = max(0, min(self.spec.native_height - 1, gy))
        return (gx, gy)

    def _write_pixel_rgb(self, r: int, g: int, b: int):
        """Menulis 1 piksel ke lokasi (cur_x, cur_y) lalu memajukan pointer jendela (Bab 10.2)."""
        if self.madctl & MADCTL_BGR:
            r, b = b, r

        gx, gy = self._logical_to_gram_xy(self._cur_x, self._cur_y)
        idx = (gy * self.spec.native_width + gx) * 3
        self.gram[idx] = r & 0xFF
        self.gram[idx + 1] = g & 0xFF
        self.gram[idx + 2] = b & 0xFF
        self.pixel_write_count += 1

        # Auto-increment & wrap-around sesuai tabel Bab 9.2.33 & 10.2
        self._cur_x += 1
        if self._cur_x > self.xe:
            self._cur_x = self.xs
            self._cur_y += 1
            if self._cur_y > self.ye:
                self._cur_y = self.ys

    def _consume_pixel_bytes(self, data: bytes):
        if not data:
            return
        self._pixel_buf.extend(data)
        bpp = self.bits_per_pixel
        buf = self._pixel_buf

        if bpp == 16:
            # 4-SPI RGB565 (Bab 8.4.2.3 hal. 92): 2 byte big-endian per piksel
            n_px = len(buf) // 2
            if n_px > 0:
                mv_flag = bool(self.madctl & MADCTL_MV)
                mx_flag = bool(self.madctl & MADCTL_MX)
                my_flag = bool(self.madctl & MADCTL_MY)
                bgr_flag = bool(self.madctl & MADCTL_BGR)
                nw = self.spec.native_width
                nh = self.spec.native_height
                gram = self.gram
                cx, cy = self._cur_x, self._cur_y
                xs, xe, ys, ye = self.xs, self.xe, self.ys, self.ye

                for i in range(0, n_px * 2, 2):
                    val16 = (buf[i] << 8) | buf[i + 1]
                    r5 = (val16 >> 11) & 0x1F
                    g6 = (val16 >> 5) & 0x3F
                    b5 = val16 & 0x1F
                    r = (r5 << 3) | (r5 >> 2)
                    g = (g6 << 2) | (g6 >> 4)
                    b = (b5 << 3) | (b5 >> 2)
                    if bgr_flag:
                        r, b = b, r
                    gx = cy if mv_flag else cx
                    gy = cx if mv_flag else cy
                    if mx_flag:
                        gx = (nw - 1) - gx
                    if my_flag:
                        gy = (nh - 1) - gy
                    if 0 <= gx < nw and 0 <= gy < nh:
                        idx = (gy * nw + gx) * 3
                        gram[idx] = r
                        gram[idx + 1] = g
                        gram[idx + 2] = b
                    cx += 1
                    if cx > xe:
                        cx = xs
                        cy += 1
                        if cy > ye:
                            cy = ys

                self._cur_x, self._cur_y = cx, cy
                self.pixel_write_count += n_px
                del buf[: n_px * 2]
                self.frame_revision += 1
        else:
            # 18-bit RGB666 (Bab 8.4.2.3 hal. 93: bit [7:2]) atau 24-bit RGB888 -> 3 byte per piksel
            n_px = len(buf) // 3
            if n_px > 0:
                mask = 0xFC if bpp == 18 else 0xFF
                for i in range(0, n_px * 3, 3):
                    self._write_pixel_rgb(buf[i] & mask, buf[i + 1] & mask, buf[i + 2] & mask)
                del buf[: n_px * 3]
                self.frame_revision += 1

    # ==================== Antarmuka 4-Line SPI (Bab 8.4.2) ====================

    def spi_write_bytes(self, dc: int, data: bytes, cs_low: bool = True):
        """
        Mengirim byte lewat antarmuka 4-Line SPI:
          - dc = 0 (DCX LOW)  : byte perintah (Command)
          - dc = 1 (DCX HIGH) : byte parameter register atau data GRAM (RAMWR/WRMEMC)
          - cs_low = False    : CSX HIGH -> seluruh SCL/SDA diabaikan (Bab 6.2 Note 3)
        """
        if not cs_low or not self.is_powered() or self.reset_n == 0:
            return
        if not data:
            return

        if dc == 0:
            for b in data:
                self._exec_command(b & 0xFF)
        else:
            if self._active_cmd in (CMD_RAMWR, CMD_WRMEMC):
                self._consume_pixel_bytes(data)
            else:
                self._param_buf.extend(data)
                self._apply_command_params()

    def spi_write_cmd(self, cmd: int, params: bytes = b""):
        """Helper praktis untuk 1 transaksi perintah SPI (DC=0 cmd, lalu DC=1 params)."""
        self.spi_write_bytes(0, bytes([cmd & 0xFF]), cs_low=True)
        if params:
            self.spi_write_bytes(1, params, cs_low=True)

    def spi_read_cmd(self, cmd: int, n_bytes: int = 1) -> bytes:
        """
        Membaca register ST7796S melalui 4-Line SPI (Bab 8.4.2.2 & Bab 9.1-9.3).
        Catatan: untuk perintah baca multi-byte (04h, 09h, D3h), byte pertama adalah dummy
        sesuai diagram waktu hal. 91 & tabel hal. 143/146/233.
        """
        if not self.is_powered() or self.reset_n == 0:
            return bytes(n_bytes)

        c = cmd & 0xFF
        if c == CMD_RDDID:
            raw = bytes([0x00, self.id1, self.id2, self.id3])
        elif c == CMD_RDID1:
            raw = bytes([self.id1])
        elif c == CMD_RDID2:
            raw = bytes([self.id2])
        elif c == CMD_RDID3:
            raw = bytes([self.id3])
        elif c == CMD_RDID4:
            # Bab 9.3.17: 1st dummy, 2nd 0x00, 3rd 0x77, 4th 0x96
            raw = bytes([0x00, 0x00, self.spec.ic_id4_hi, self.spec.ic_id4_lo])
        elif c == CMD_RDDPM:
            val = (
                (0x80 if self.sleep_out else 0x00)   # BSTON
                | (0x40 if self.idle_mode else 0x00) # IDMON
                | (0x20 if self.partial_mode else 0x00)
                | (0x10 if self.sleep_out else 0x00) # SLPOUT
                | (0x08 if self.normal_mode else 0x00)
                | (0x04 if self.display_on else 0x00)
            )
            raw = bytes([val])
        elif c == CMD_RDDMADCTL:
            raw = bytes([self.madctl & 0xFC])
        elif c == CMD_RDDCOLMOD:
            raw = bytes([self.colmod & 0x77])
        elif c == CMD_RDDIM:
            val = (0x20 if self.inversion_on else 0x00)
            raw = bytes([val])
        elif c == CMD_RDDSM:
            val = (0x80 if self.tearing_on else 0x00) | (0x40 if self.tearing_mode else 0x00)
            raw = bytes([val])
        elif c == CMD_RDDSDR:
            raw = bytes([0xC0 if self.sleep_out else 0x00])
        elif c == CMD_RDDST:
            b1 = (0x80 if self.sleep_out else 0x00) | ((self.madctl & 0xF8) >> 1)
            b2 = (
                ((self.colmod & 0x07) << 4)
                | (0x08 if self.idle_mode else 0x00)
                | (0x04 if self.partial_mode else 0x00)
                | (0x02 if self.sleep_out else 0x00)
                | (0x01 if self.normal_mode else 0x00)
            )
            b3 = (
                (0x20 if self.inversion_on else 0x00)
                | (0x04 if self.display_on else 0x00)
                | (0x02 if self.tearing_on else 0x00)
            )
            b4 = 0x20 if self.tearing_mode else 0x00
            raw = bytes([0x00, b1, b2, b3, b4])
        elif c == CMD_RDDISBV:
            raw = bytes([self.brightness])
        elif c == CMD_RDCTRLD:
            raw = bytes([self.ctrl_display & 0x2C])
        elif c == CMD_RDCABC:
            raw = bytes([self.cabc_mode & 0x03])
        elif c == CMD_RDCABCMB:
            raw = bytes([self.cabc_min_brightness])
        else:
            raw = bytes(n_bytes)

        if len(raw) >= n_bytes:
            return raw[:n_bytes]
        return raw + bytes(n_bytes - len(raw))

    def _exec_command(self, cmd: int):
        self._active_cmd = cmd
        self._param_buf.clear()
        self._pixel_buf.clear()
        self.cmd_count += 1

        if cmd == CMD_NOP:
            return
        if cmd == CMD_SWRESET:
            self.sw_reset()
        elif cmd == CMD_SLPIN:
            self.sleep_out = False
            self.brightness = 0x00
            self.frame_revision += 1
        elif cmd == CMD_SLPOUT:
            self.sleep_out = True
            self.frame_revision += 1
        elif cmd == CMD_PTLON:
            self.partial_mode = True
            self.normal_mode = False
            self.frame_revision += 1
        elif cmd == CMD_NORON:
            self.normal_mode = True
            self.partial_mode = False
            self.frame_revision += 1
        elif cmd == CMD_INVOFF:
            self.inversion_on = False
            self.frame_revision += 1
        elif cmd == CMD_INVON:
            self.inversion_on = True
            self.frame_revision += 1
        elif cmd == CMD_DISPOFF:
            self.display_on = False
            self.frame_revision += 1
        elif cmd == CMD_DISPON:
            self.display_on = True
            self.frame_revision += 1
        elif cmd == CMD_IDMOFF:
            self.idle_mode = False
            self.frame_revision += 1
        elif cmd == CMD_IDMON:
            self.idle_mode = True
            self.frame_revision += 1
        elif cmd == CMD_TEOFF:
            self.tearing_on = False
        elif cmd == CMD_RAMWR:
            # Bab 9.2.22: reset pointer ke Start Column / Start Row
            self._cur_x = self.xs
            self._cur_y = self.ys

    def _apply_command_params(self):
        cmd = self._active_cmd
        p = self._param_buf

        if cmd == CMD_CSCON and len(p) >= 1:
            code = p[-1]
            if code == 0xC3:
                self.cmd2_part1_enabled = True
            elif code == 0x96:
                self.cmd2_part2_enabled = True
            elif code == 0x3C:
                self.cmd2_part1_enabled = False
            elif code == 0x69:
                self.cmd2_part2_enabled = False
            return

        if cmd in _CMD2_SET:
            # Perintah Table 2 hanya diterima jika CSCON sudah dibuka (Bab 9.3.23)
            if self.cmd2_part1_enabled or self.cmd2_part2_enabled:
                self.cmd2_regs[cmd] = bytes(p)
            return

        if cmd == CMD_CASET and len(p) >= 4:
            xs = (p[0] << 8) | p[1]
            xe = (p[2] << 8) | p[3]
            max_x = self.width - 1
            if 0 <= xs <= xe <= max_x:
                self.xs = xs
                self.xe = xe
                self._cur_x = xs
        elif cmd == CMD_RASET and len(p) >= 4:
            ys = (p[0] << 8) | p[1]
            ye = (p[2] << 8) | p[3]
            max_y = self.height - 1
            if 0 <= ys <= ye <= max_y:
                self.ys = ys
                self.ye = ye
                self._cur_y = ys
        elif cmd == CMD_MADCTL and len(p) >= 1:
            self.madctl = p[0] & 0xFC
            # Pastikan jendela aktif tetap dalam batas dimensi baru bila MV berubah
            if self.xe >= self.width:
                self.xe = self.width - 1
            if self.ye >= self.height:
                self.ye = self.height - 1
            self.frame_revision += 1
        elif cmd == CMD_COLMOD and len(p) >= 1:
            fmt = p[0] & 0x07
            if fmt in (0x05, 0x06, 0x07):
                self.colmod = p[0] & 0x77
        elif cmd == CMD_PTLAR and len(p) >= 4:
            self.ptl_start = ((p[0] << 8) | p[1]) % self.spec.native_height
            self.ptl_end = ((p[2] << 8) | p[3]) % self.spec.native_height
            self.frame_revision += 1
        elif cmd == CMD_VSCRDEF and len(p) >= 6:
            self.vscr_tfa = (p[0] << 8) | p[1]
            self.vscr_vsa = (p[2] << 8) | p[3]
            self.vscr_bfa = (p[4] << 8) | p[5]
            self.frame_revision += 1
        elif cmd == CMD_VSCSAD and len(p) >= 2:
            self.vscr_start = ((p[0] << 8) | p[1]) % self.spec.native_height
            self.frame_revision += 1
        elif cmd == CMD_TEON and len(p) >= 1:
            self.tearing_on = True
            self.tearing_mode = p[0] & 0x01
        elif cmd == CMD_STE and len(p) >= 2:
            self.tear_scanline = (p[0] << 8) | p[1]
        elif cmd == CMD_WRDISBV and len(p) >= 1:
            self.brightness = p[0]
        elif cmd == CMD_WRCTRLD and len(p) >= 1:
            self.ctrl_display = p[0] & 0x2C
        elif cmd == CMD_WRCABC and len(p) >= 1:
            self.cabc_mode = p[0] & 0xB3
        elif cmd == CMD_WRCABCMB and len(p) >= 1:
            self.cabc_min_brightness = p[0]

    # ==================== Helper Gambar Cepat (Untuk Pengujian & Demo) ====================

    def fill_rect_rgb565(self, x: int, y: int, w: int, h: int, color565: int):
        """Mengisi kotak lewat perintah SPI asli CASET -> RASET -> RAMWR (RGB565)."""
        if w <= 0 or h <= 0:
            return
        x0 = max(0, min(self.width - 1, x))
        y0 = max(0, min(self.height - 1, y))
        x1 = max(x0, min(self.width - 1, x + w - 1))
        y1 = max(y0, min(self.height - 1, y + h - 1))
        self.spi_write_cmd(CMD_CASET, struct.pack(">HH", x0, x1))
        self.spi_write_cmd(CMD_RASET, struct.pack(">HH", y0, y1))
        self.spi_write_cmd(CMD_RAMWR)
        px = struct.pack(">H", color565 & 0xFFFF)
        count = (x1 - x0 + 1) * (y1 - y0 + 1)
        self.spi_write_bytes(1, px * count)

    def get_pixel(self, lx: int, ly: int) -> Tuple[int, int, int]:
        """Membaca nilai RGB888 piksel yang tersimpan di GRAM pada koordinat logis (lx, ly)."""
        gx, gy = self._logical_to_gram_xy(lx, ly)
        idx = (gy * self.spec.native_width + gx) * 3
        return (self.gram[idx], self.gram[idx + 1], self.gram[idx + 2])

    # ==================== Render Output Panel & Ekspor PNG (Pure Python) ====================

    def get_visible_rgb(self) -> bytes:
        """
        Menghasilkan buffer RGB888 akhir yang terlihat di panel (320x480) setelah menerapkan:
          - Power Off / Sleep In / Display Off / Backlight Off -> gelap
          - Partial Display Mode (PTLON + PTLAR) -> area di luar jendela partial gelap
          - Idle Mode On (IDMON) -> kuantisasi 8 warna MSB (Bab 9.2.31 hal. 189)
          - Display Inversion On (INVON) -> inversi 255 - C (Bab 9.2.17)
        """
        nw, nh = self.spec.native_width, self.spec.native_height
        total = nw * nh * 3
        if not self.is_powered() or self.reset_n == 0 or not self.sleep_out or not self.display_on:
            return bytes(total)
        if not self.backlight_on:
            return bytes(total)

        out = bytearray(self.gram)

        if self.partial_mode:
            s, e = self.ptl_start, self.ptl_end
            row_bytes = nw * 3
            for row in range(nh):
                in_area = (s <= row <= e) if (s <= e) else (row >= s or row <= e)
                if not in_area:
                    start = row * row_bytes
                    out[start : start + row_bytes] = bytes(row_bytes)

        if self.idle_mode:
            # Bab 9.2.31 hal. 189: 8-color menggunakan MSB tiap kanal R, G, B
            for i in range(total):
                out[i] = 255 if (out[i] & 0x80) else 0

        if self.inversion_on:
            for i in range(total):
                out[i] = 255 - out[i]

        return bytes(out)

    def export_png_bytes(self, scale_div: int = 1, landscape_mount: bool = False) -> bytes:
        """
        Mengekspor tampilan panel saat ini ke PNG (pure Python + zlib, tanpa Pillow).
        - landscape_mount=False : orientasi kaca fisik asli 320x480 (potret)
        - landscape_mount=True  : orientasi modul terpasang mendatar 480x320 (lanskap)
        """
        nw, nh = self.spec.native_width, self.spec.native_height
        rgb = self.get_visible_rgb()
        step = max(1, int(scale_div))

        raw_rows = bytearray()
        if not landscape_mount:
            out_w = nw // step
            out_h = nh // step
            for y in range(0, out_h * step, step):
                raw_rows.append(0)  # Filter type 0 (None)
                base = y * nw * 3
                if step == 1:
                    raw_rows.extend(rgb[base : base + nw * 3])
                else:
                    for x in range(0, out_w * step, step):
                        i = base + x * 3
                        raw_rows.extend(rgb[i : i + 3])
        else:
            # Panel 320x480 dipasang mendatar -> visual (vx: 0..479, vy: 0..319) membaca GRAM (gx=vy, gy=vx)
            out_w = nh // step
            out_h = nw // step
            stride = nw * 3 * step
            for vy in range(0, out_h * step, step):
                raw_rows.append(0)  # Filter type 0 (None)
                row = bytearray(out_w * 3)
                off = vy * 3
                row[0::3] = rgb[off : off + out_w * stride : stride]
                row[1::3] = rgb[off + 1 : off + 1 + out_w * stride : stride]
                row[2::3] = rgb[off + 2 : off + 2 + out_w * stride : stride]
                raw_rows.extend(row)

        def _chunk(tag: bytes, payload: bytes) -> bytes:
            crc = binascii.crc32(tag + payload) & 0xFFFFFFFF
            return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", out_w, out_h, 8, 2, 0, 0, 0)
        idat = zlib.compress(bytes(raw_rows), level=6)
        return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")

    def estimated_current_ma(self) -> float:
        """Estimasi konsumsi arus total (IC ST7796S Bab 7.3 + lampu latar modul LED)."""
        if not self.is_powered():
            return 0.0
        ic_ma = self.spec.idd_normal_typ_ma if self.sleep_out else self.spec.idd_standby_typ_ma
        bl_ma = self.spec.backlight_typ_ma if (self.backlight_on and self.display_on and self.sleep_out) else 0.0
        return round(ic_ma + bl_ma, 3)

    def power_level_name(self) -> str:
        """Nama 6 level daya sesuai Bab 11.1 datasheet ST7796S."""
        if not self.is_powered():
            return "POWER_OFF"
        if not self.sleep_out:
            return "SLEEP_IN"
        mode_str = "PARTIAL" if self.partial_mode else "NORMAL"
        idle_str = "IDLE_ON_8COLOR" if self.idle_mode else "IDLE_OFF_FULLCOLOR"
        return f"{mode_str}_{idle_str}"

    def get_status(self) -> Dict:
        """Ringkasan status register & elektrik ST7796S untuk diagnostik / API web."""
        return {
            "model": self.spec.model,
            "datasheet": self.spec.datasheet_ref,
            "powered": self.is_powered(),
            "vdd_v": round(self.vdd_v, 2),
            "vddi_v": round(self.vddi_v, 2),
            "backlight_on": self.backlight_on,
            "power_level": self.power_level_name(),
            "current_ma": self.estimated_current_ma(),
            "sleep_out": self.sleep_out,
            "display_on": self.display_on,
            "inversion_on": self.inversion_on,
            "idle_mode": self.idle_mode,
            "partial_mode": self.partial_mode,
            "width": self.width,
            "height": self.height,
            "madctl": f"0x{self.madctl:02X}",
            "colmod": f"0x{self.colmod:02X}",
            "bpp": self.bits_per_pixel,
            "window": [self.xs, self.ys, self.xe, self.ye],
            "cmd2_unlocked": self.cmd2_part1_enabled or self.cmd2_part2_enabled,
            "ic_id4": f"0x{self.spec.ic_id4_hi:02X}{self.spec.ic_id4_lo:02X}",
            "cmd_count": self.cmd_count,
            "pixel_write_count": self.pixel_write_count,
            "frame_revision": self.frame_revision,
        }


def _self_test():
    tft = ST7796SDisplay()
    print(f"=== UJI SATUAN {tft.spec.model} ({tft.spec.datasheet_ref}) ===")
    print(f"Resolusi asli: {tft.spec.native_width}x{tft.spec.native_height} | "
          f"GRAM: {len(tft.gram):,} byte | VDD: {tft.spec.vdd_min_v}-{tft.spec.vdd_max_v} V\n")

    # 1. Verifikasi ID silikon ST7796S (RDID4 D3h -> 0x00, 0x00, 0x77, 0x96)
    id4 = tft.spi_read_cmd(CMD_RDID4, 4)
    assert id4[2] == 0x77 and id4[3] == 0x96, f"ID4 salah: {id4.hex()}"
    print(f"[OK] RDID4 (0xD3) = {id4.hex(' ')} -> kode silikon 0x{id4[2]:02X}{id4[3]:02X} (ST7796S)")

    # 2. Verifikasi urutan inisialisasi standar ST7796S + CSCON (Command Table 2)
    tft.spi_write_cmd(CMD_SWRESET)
    tft.spi_write_cmd(CMD_SLPOUT)
    tft.spi_write_cmd(CMD_CSCON, bytes([0xC3]))  # Buka Command Table 2 Part I
    tft.spi_write_cmd(CMD_CSCON, bytes([0x96]))  # Buka Command Table 2 Part II
    tft.spi_write_cmd(CMD_DIC, bytes([0x01]))    # 1-dot inversion
    tft.spi_write_cmd(CMD_VCMPCTL, bytes([0x1C]))
    tft.spi_write_cmd(CMD_CSCON, bytes([0x3C]))  # Kunci kembali
    tft.spi_write_cmd(CMD_CSCON, bytes([0x69]))
    assert not tft.cmd2_part1_enabled and not tft.cmd2_part2_enabled

    # Set orientasi lanskap 480x320 (MV=1, MX=0, BGR=1 -> 0x28) & RGB565 (0x55)
    tft.spi_write_cmd(CMD_MADCTL, bytes([MADCTL_MV | MADCTL_BGR]))
    tft.spi_write_cmd(CMD_COLMOD, bytes([0x55]))
    tft.spi_write_cmd(CMD_DISPON)
    assert (tft.width, tft.height) == (480, 320), f"Dimensi salah: {tft.width}x{tft.height}"
    assert tft.bits_per_pixel == 16
    assert tft.spi_read_cmd(CMD_RDDCOLMOD, 1)[0] == 0x55
    print(f"[OK] Init lanskap: {tft.width}x{tft.height} | COLMOD=0x55 (RGB565) | "
          f"Power={tft.power_level_name()} ({tft.estimated_current_ma()} mA)")

    # 3. Uji tulis piksel RGB565 (CASET/RASET/RAMWR) & WRMEMC (Write Memory Continue)
    c_green = rgb888_to_rgb565(34, 197, 94)
    tft.fill_rect_rgb565(10, 20, 40, 30, c_green)
    # Karena MADCTL BGR=1, R dan B bertukar saat disimpan di GRAM
    px_stored = tft.get_pixel(15, 25)
    exp_r, exp_g, exp_b = rgb565_to_rgb888(c_green)
    assert px_stored == (exp_b, exp_g, exp_r), f"Piksel BGR tidak cocok: {px_stored}"
    print(f"[OK] fill_rect_rgb565 (40x30) + MADCTL BGR=1 terverifikasi ({tft.pixel_write_count} piksel)")

    # 4. Uji mode RGB (BGR=0), INVON, dan IDMON (8 warna)
    tft.spi_write_cmd(CMD_MADCTL, bytes([0x00]))  # Potret 320x480, RGB
    c_red = rgb888_to_rgb565(240, 30, 20)
    tft.fill_rect_rgb565(0, 0, 8, 8, c_red)
    assert tft.get_pixel(0, 0) == rgb565_to_rgb888(c_red)

    tft.spi_write_cmd(CMD_IDMON)
    vis_idle = tft.get_visible_rgb()
    assert (vis_idle[0], vis_idle[1], vis_idle[2]) == (255, 0, 0), "IDMON harus kuantisasi ke merah murni (255,0,0)"
    tft.spi_write_cmd(CMD_INVON)
    vis_inv = tft.get_visible_rgb()
    assert (vis_inv[0], vis_inv[1], vis_inv[2]) == (0, 255, 255), "INVON harus membalik merah -> sian (0,255,255)"
    tft.spi_write_cmd(CMD_INVOFF)
    tft.spi_write_cmd(CMD_IDMOFF)
    print("[OK] Mode 8-warna (IDMON 0x39) & inversi (INVON 0x21) sesuai datasheet")

    # 5. Uji CSX=1 mengabaikan data SPI & uji ekspor PNG
    before_cmds = tft.cmd_count
    tft.spi_write_bytes(0, bytes([CMD_DISPOFF]), cs_low=False)
    assert tft.cmd_count == before_cmds and tft.display_on, "CSX HIGH harus mengabaikan perintah SPI"
    png_data = tft.export_png_bytes(scale_div=2)
    assert png_data.startswith(b"\x89PNG\r\n\x1a\n")
    print(f"[OK] Aturan CSX=1 & ekspor PNG 160x240 berhasil ({len(png_data)} byte)")

    # 6. Uji RDDST (09h) & RDDPM (0Ah)
    dpm = tft.spi_read_cmd(CMD_RDDPM, 1)[0]
    assert (dpm & 0x9C) == 0x9C, f"RDDPM tidak sesuai: 0x{dpm:02X}"
    print(f"[OK] RDDPM (0x0A) = 0x{dpm:02X} | Status ringkas: {tft.get_status()['power_level']}")
    print("\nSEMUA PENGUJIAN SATUAN ST7796S LULUS 100%!")


if __name__ == "__main__":
    _self_test()
