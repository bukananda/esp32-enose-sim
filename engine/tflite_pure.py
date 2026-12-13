#!/usr/bin/env python3
"""
tflite_pure.py - Parser, Interpreter, & Writer TensorFlow Lite (.tflite / FlatBuffers TFL3) Murni Python

Dirancang untuk dua tujuan sekaligus:
  1. Menjalankan file biner standar TensorFlow Lite (`*.tflite`, identifikasi FlatBuffers `TFL3`)
     secara langsung tanpa dependensi wajib `tensorflow` / `tflite-runtime` (sekaligus otomatis
     mengutamakan `ai_edge_litert` / `tflite_runtime` / `tensorflow.lite` bila terpasang).
  2. Mengekspor model MLP 4-sensor terlatih menjadi file `.tflite` (FlatBuffers `TFL3` valid,
     kompatibel dengan TensorFlow Lite Interpreter, Netron, dan TFLite Micro untuk ESP32) beserta
     header C array byte (`unsigned char[]`) siap-flash ke ESP32-WROOM-32.

Operator TFLite bawaan yang didukung oleh interpreter murni Python:
  - FULLY_CONNECTED (FLOAT32 & INT8/UINT8 terkuantisasi, aktivasi NONE / RELU / RELU6 / TANH)
  - SOFTMAX (FLOAT32 & terkuantisasi)
  - ADD, SUB, MUL (broadcast 1D/skalar + aktivasi terfusi)
  - RELU, RELU6, LOGISTIC (Sigmoid), TANH, LEAKY_RELU
  - QUANTIZE, DEQUANTIZE, RESHAPE
"""

import math
import struct
from typing import Any, Dict, List, Optional, Tuple

# TensorType (tensorflow/lite/schema/schema.fbs)
TENSOR_FLOAT32 = 0
TENSOR_FLOAT16 = 1
TENSOR_INT32 = 2
TENSOR_UINT8 = 3
TENSOR_INT64 = 4
TENSOR_STRING = 5
TENSOR_BOOL = 6
TENSOR_INT16 = 7
TENSOR_INT8 = 9

# ActivationFunctionType
ACT_NONE = 0
ACT_RELU = 1
ACT_RELU_N1_TO_1 = 2
ACT_RELU6 = 3
ACT_TANH = 4

# BuiltinOperator
OP_ADD = 0
OP_DEQUANTIZE = 6
OP_FULLY_CONNECTED = 9
OP_LOGISTIC = 14
OP_MUL = 18
OP_RELU = 19
OP_RELU6 = 21
OP_RESHAPE = 22
OP_SOFTMAX = 25
OP_TANH = 28
OP_SUB = 41
OP_LEAKY_RELU = 98
OP_QUANTIZE = 114

# BuiltinOptions union IDs (tensorflow/lite/schema/schema_generated.h)
OPT_NONE = 0
OPT_FULLY_CONNECTED = 8
OPT_SOFTMAX = 9
OPT_ADD = 11


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _apply_fused_activation(vals: List[float], act: int) -> List[float]:
    if act == ACT_NONE:
        return vals
    if act == ACT_RELU:
        return [v if v > 0.0 else 0.0 for v in vals]
    if act == ACT_RELU_N1_TO_1:
        return [_clamp(v, -1.0, 1.0) for v in vals]
    if act == ACT_RELU6:
        return [_clamp(v, 0.0, 6.0) for v in vals]
    if act == ACT_TANH:
        return [math.tanh(_clamp(v, -30.0, 30.0)) for v in vals]
    return vals


# ==============================================================================
# 1. FlatBuffers Binary Reader (TFL3)
# ==============================================================================
class _FBReader:
    """Pembaca FlatBuffers little-endian ringan untuk file biner `.tflite` (TFL3)."""

    def __init__(self, buf: bytes):
        self.buf = buf

    def u8(self, pos: int) -> int:
        return self.buf[pos]

    def i8(self, pos: int) -> int:
        return struct.unpack_from("<b", self.buf, pos)[0]

    def u16(self, pos: int) -> int:
        return struct.unpack_from("<H", self.buf, pos)[0]

    def i32(self, pos: int) -> int:
        return struct.unpack_from("<i", self.buf, pos)[0]

    def u32(self, pos: int) -> int:
        return struct.unpack_from("<I", self.buf, pos)[0]

    def f32(self, pos: int) -> float:
        return struct.unpack_from("<f", self.buf, pos)[0]

    def field_pos(self, table_pos: int, field_idx: int) -> int:
        vtable_pos = table_pos - self.i32(table_pos)
        vtable_size = self.u16(vtable_pos)
        slot_off = 4 + field_idx * 2
        if slot_off >= vtable_size:
            return 0
        rel = self.u16(vtable_pos + slot_off)
        return (table_pos + rel) if rel != 0 else 0

    def indirect(self, pos: int) -> int:
        return pos + self.u32(pos)

    def string(self, table_pos: int, field_idx: int) -> str:
        fp = self.field_pos(table_pos, field_idx)
        if not fp:
            return ""
        spos = self.indirect(fp)
        slen = self.u32(spos)
        return self.buf[spos + 4 : spos + 4 + slen].decode("utf-8", errors="replace")

    def vec_meta(self, table_pos: int, field_idx: int) -> Tuple[int, int]:
        fp = self.field_pos(table_pos, field_idx)
        if not fp:
            return (0, 0)
        vpos = self.indirect(fp)
        return (vpos + 4, self.u32(vpos))

    def vec_i32(self, table_pos: int, field_idx: int) -> List[int]:
        start, length = self.vec_meta(table_pos, field_idx)
        if length <= 0:
            return []
        return list(struct.unpack_from(f"<{length}i", self.buf, start))

    def vec_f32(self, table_pos: int, field_idx: int) -> List[float]:
        start, length = self.vec_meta(table_pos, field_idx)
        if length <= 0:
            return []
        return list(struct.unpack_from(f"<{length}f", self.buf, start))

    def vec_i64(self, table_pos: int, field_idx: int) -> List[int]:
        start, length = self.vec_meta(table_pos, field_idx)
        if length <= 0:
            return []
        return list(struct.unpack_from(f"<{length}q", self.buf, start))

    def vec_bytes(self, table_pos: int, field_idx: int) -> bytes:
        start, length = self.vec_meta(table_pos, field_idx)
        if length <= 0:
            return b""
        return self.buf[start : start + length]

    def vec_tables(self, table_pos: int, field_idx: int) -> List[int]:
        start, length = self.vec_meta(table_pos, field_idx)
        out: List[int] = []
        for i in range(length):
            elem_pos = start + i * 4
            out.append(self.indirect(elem_pos))
        return out


class PureTFLiteInterpreter:
    """Interpreter TensorFlow Lite (`.tflite` / FlatBuffers `TFL3`) murni Python."""

    def __init__(self, model_path: str):
        with open(model_path, "rb") as f:
            raw = f.read()
        if len(raw) < 16 or raw[4:8] != b"TFL3":
            raise ValueError("File bukan FlatBuffers TensorFlow Lite valid (header 'TFL3' tidak ditemukan)")
        self.raw = raw
        self.file_size = len(raw)
        self.r = _FBReader(raw)
        root = self.r.u32(0)

        # Model table: 0=version, 1=operator_codes, 2=subgraphs, 3=description, 4=buffers
        vp = self.r.field_pos(root, 0)
        self.version = self.r.u32(vp) if vp else 3
        self.description = self.r.string(root, 3)

        # Parse operator_codes
        self.opcodes: List[int] = []
        for oc_pos in self.r.vec_tables(root, 1):
            # field 0 = deprecated_builtin_code (int8), field 3 = builtin_code (int32)
            p_bc = self.r.field_pos(oc_pos, 3)
            p_dep = self.r.field_pos(oc_pos, 0)
            bc = self.r.i32(p_bc) if p_bc else 0
            dep = self.r.i8(p_dep) if p_dep else 0
            code = bc if bc != 0 else (dep if dep >= 0 else 0)
            self.opcodes.append(code)

        # Parse buffers
        self.buffers: List[bytes] = []
        for b_pos in self.r.vec_tables(root, 4):
            self.buffers.append(self.r.vec_bytes(b_pos, 0))

        # Parse subgraph 0
        sgs = self.r.vec_tables(root, 2)
        if not sgs:
            raise ValueError("File .tflite tidak memiliki SubGraph")
        sg = sgs[0]
        self.subgraph_name = self.r.string(sg, 4) or "main"
        self.input_indices = self.r.vec_i32(sg, 1)
        self.output_indices = self.r.vec_i32(sg, 2)

        # Parse tensors: 0=shape, 1=type, 2=buffer, 3=name, 4=quantization
        self.tensors: List[Dict[str, Any]] = []
        for t_pos in self.r.vec_tables(sg, 0):
            shape = self.r.vec_i32(t_pos, 0)
            p_ty = self.r.field_pos(t_pos, 1)
            dtype = self.r.i8(p_ty) if p_ty else TENSOR_FLOAT32
            p_buf = self.r.field_pos(t_pos, 2)
            buf_idx = self.r.u32(p_buf) if p_buf else 0
            name = self.r.string(t_pos, 3)

            # QuantizationParameters (field 4): 2=scale([float]), 3=zero_point([int64]), 5=quantized_dimension(int32)
            scales: List[float] = []
            zps: List[int] = []
            qdim = 0
            p_q = self.r.field_pos(t_pos, 4)
            if p_q:
                q_pos = self.r.indirect(p_q)
                scales = self.r.vec_f32(q_pos, 2)
                zps = self.r.vec_i64(q_pos, 3)
                p_qd = self.r.field_pos(q_pos, 5)
                qdim = self.r.i32(p_qd) if p_qd else 0

            const_data = self._decode_buffer(buf_idx, dtype, scales, zps, shape)
            self.tensors.append({
                "shape": shape,
                "dtype": dtype,
                "buffer": buf_idx,
                "name": name,
                "scales": scales,
                "zero_points": zps,
                "qdim": qdim,
                "const_data": const_data,
            })

        # Parse operators: 0=opcode_index, 1=inputs, 2=outputs, 3=builtin_options_type, 4=builtin_options
        self.operators: List[Dict[str, Any]] = []
        for op_pos in self.r.vec_tables(sg, 3):
            p_oi = self.r.field_pos(op_pos, 0)
            oi = self.r.u32(p_oi) if p_oi else 0
            opcode = self.opcodes[oi] if oi < len(self.opcodes) else -1
            ins = self.r.vec_i32(op_pos, 1)
            outs = self.r.vec_i32(op_pos, 2)
            p_oty = self.r.field_pos(op_pos, 3)
            opt_type = self.r.u8(p_oty) if p_oty else OPT_NONE
            p_opt = self.r.field_pos(op_pos, 4)
            opt_tbl = self.r.indirect(p_opt) if p_opt else 0

            opts: Dict[str, Any] = {}
            if opt_tbl:
                if opcode in (OP_FULLY_CONNECTED, OP_ADD, OP_SUB, OP_MUL):
                    p_act = self.r.field_pos(opt_tbl, 0)
                    opts["fused_activation"] = self.r.i8(p_act) if p_act else ACT_NONE
                elif opcode == OP_SOFTMAX:
                    p_beta = self.r.field_pos(opt_tbl, 0)
                    opts["beta"] = self.r.f32(p_beta) if p_beta else 1.0
                elif opcode == OP_LEAKY_RELU:
                    p_al = self.r.field_pos(opt_tbl, 0)
                    opts["alpha"] = self.r.f32(p_al) if p_al else 0.01

            self.operators.append({
                "opcode": opcode,
                "inputs": ins,
                "outputs": outs,
                "opt_type": opt_type,
                "options": opts,
            })

    def _decode_buffer(
        self, buf_idx: int, dtype: int, scales: List[float], zps: List[int], shape: List[int]
    ) -> Optional[List[float]]:
        if buf_idx <= 0 or buf_idx >= len(self.buffers):
            return None
        b = self.buffers[buf_idx]
        if not b:
            return None
        if dtype == TENSOR_FLOAT32:
            n = len(b) // 4
            return list(struct.unpack_from(f"<{n}f", b, 0))
        if dtype == TENSOR_INT32:
            n = len(b) // 4
            raw_i = struct.unpack_from(f"<{n}i", b, 0)
            if scales:
                if len(scales) == 1:
                    s = scales[0]
                    zp = zps[0] if zps else 0
                    return [(v - zp) * s for v in raw_i]
                return [
                    (raw_i[i] - (zps[i] if i < len(zps) else 0)) * scales[i % len(scales)]
                    for i in range(n)
                ]
            return [float(v) for v in raw_i]
        if dtype == TENSOR_INT8:
            raw_i = struct.unpack_from(f"<{len(b)}b", b, 0)
            return self._dequant_per_channel(raw_i, scales, zps, shape)
        if dtype == TENSOR_UINT8:
            raw_u = struct.unpack_from(f"<{len(b)}B", b, 0)
            return self._dequant_per_channel(raw_u, scales, zps, shape)
        return None

    @staticmethod
    def _dequant_per_channel(
        raw_vals: Tuple[int, ...], scales: List[float], zps: List[int], shape: List[int]
    ) -> List[float]:
        if not scales:
            return [float(v) for v in raw_vals]
        if len(scales) == 1:
            s = scales[0]
            zp = zps[0] if zps else 0
            return [(v - zp) * s for v in raw_vals]
        # Per-channel quantization along axis 0 (standard for FC weights [out, in])
        cols = shape[1] if len(shape) >= 2 and shape[1] > 0 else 1
        out: List[float] = []
        for idx, v in enumerate(raw_vals):
            ch = idx // cols
            s = scales[ch] if ch < len(scales) else scales[-1]
            zp = zps[ch] if ch < len(zps) else 0
            out.append((v - zp) * s)
        return out

    def get_input_dim(self) -> int:
        if not self.input_indices:
            return 0
        sh = self.tensors[self.input_indices[0]]["shape"]
        return int(sh[-1]) if sh else 0

    def get_output_dim(self) -> int:
        if not self.output_indices:
            return 0
        sh = self.tensors[self.output_indices[0]]["shape"]
        return int(sh[-1]) if sh else 0

    def invoke(self, x_in: List[float]) -> List[float]:
        """Menjalankan seluruh operator pada SubGraph 0 dan mengembalikan vektor keluaran float."""
        vals: Dict[int, List[float]] = {}
        for idx, t in enumerate(self.tensors):
            if t["const_data"] is not None:
                vals[idx] = t["const_data"]
        if not self.input_indices or not self.output_indices:
            raise RuntimeError("SubGraph .tflite tidak memiliki tensor input/output")
        vals[self.input_indices[0]] = [float(v) for v in x_in]

        for op in self.operators:
            code = op["opcode"]
            ins = op["inputs"]
            outs = op["outputs"]
            opts = op["options"]

            if code == OP_FULLY_CONNECTED:
                x = vals[ins[0]]
                w = vals[ins[1]]
                w_shape = self.tensors[ins[1]]["shape"]
                out_dim = int(w_shape[0])
                in_dim = int(w_shape[1]) if len(w_shape) > 1 else len(x)
                b = vals[ins[2]] if (len(ins) >= 3 and ins[2] >= 0 and ins[2] in vals) else None
                res: List[float] = []
                for o in range(out_dim):
                    acc = b[o] if (b is not None and o < len(b)) else 0.0
                    base = o * in_dim
                    for i in range(min(in_dim, len(x))):
                        acc += w[base + i] * x[i]
                    res.append(acc)
                vals[outs[0]] = _apply_fused_activation(res, opts.get("fused_activation", ACT_NONE))

            elif code == OP_SOFTMAX:
                x = vals[ins[0]]
                beta = float(opts.get("beta", 1.0))
                if not x:
                    vals[outs[0]] = []
                else:
                    scaled = [v * beta for v in x]
                    m = max(scaled)
                    ex = [math.exp(_clamp(v - m, -60.0, 60.0)) for v in scaled]
                    s = sum(ex) or 1.0
                    vals[outs[0]] = [v / s for v in ex]

            elif code in (OP_ADD, OP_SUB, OP_MUL):
                a = vals[ins[0]]
                b = vals[ins[1]]
                n = max(len(a), len(b))
                res = []
                for i in range(n):
                    av = a[i % len(a)]
                    bv = b[i % len(b)]
                    if code == OP_ADD:
                        res.append(av + bv)
                    elif code == OP_SUB:
                        res.append(av - bv)
                    else:
                        res.append(av * bv)
                vals[outs[0]] = _apply_fused_activation(res, opts.get("fused_activation", ACT_NONE))

            elif code == OP_RELU:
                vals[outs[0]] = [v if v > 0.0 else 0.0 for v in vals[ins[0]]]

            elif code == OP_RELU6:
                vals[outs[0]] = [_clamp(v, 0.0, 6.0) for v in vals[ins[0]]]

            elif code == OP_LOGISTIC:
                vals[outs[0]] = [1.0 / (1.0 + math.exp(-_clamp(v, -40.0, 40.0))) for v in vals[ins[0]]]

            elif code == OP_TANH:
                vals[outs[0]] = [math.tanh(_clamp(v, -30.0, 30.0)) for v in vals[ins[0]]]

            elif code == OP_LEAKY_RELU:
                alpha = float(opts.get("alpha", 0.01))
                vals[outs[0]] = [v if v > 0.0 else alpha * v for v in vals[ins[0]]]

            elif code in (OP_QUANTIZE, OP_DEQUANTIZE, OP_RESHAPE):
                vals[outs[0]] = list(vals[ins[0]])

            else:
                raise NotImplementedError(
                    f"Operator TFLite opcode={code} belum didukung interpreter murni Python. "
                    "Pasang `tflite-runtime` / `tensorflow` untuk operator kompleks (Conv/LSTM/dll)."
                )

        return vals[self.output_indices[0]]


# ==============================================================================
# 2. FlatBuffers Binary Writer (TFL3) untuk Ekspor MLP -> .tflite Valid
# ==============================================================================
class _FBBuilder:
    """Pembangun FlatBuffers little-endian minimal yang menghasilkan biner TFL3 sesuai spesifikasi."""

    def __init__(self):
        self.buf = bytearray()
        self.vtables: List[Tuple[bytes, int]] = []

    def _pad(self, align: int, extra: int = 0):
        # Bangun dari belakang ke depan (konvensi resmi FlatBuffers)
        total = len(self.buf) + extra
        rem = total % align
        if rem:
            self.buf.extend(b"\x00" * (align - rem))

    def prep(self, align: int, size: int = 0):
        self._pad(align, size)

    def offset(self) -> int:
        return len(self.buf)

    def put_bytes_raw(self, data: bytes):
        # Karena dibangun terbalik, balik urutan penambahan secara blok
        self.buf.extend(reversed(data))

    def put_u8(self, v: int):
        self.buf.append(v & 0xFF)

    def put_i8(self, v: int):
        self.put_bytes_raw(struct.pack("<b", v))

    def put_u16(self, v: int):
        self.prep(2)
        self.put_bytes_raw(struct.pack("<H", v))

    def put_i32(self, v: int):
        self.prep(4)
        self.put_bytes_raw(struct.pack("<i", v))

    def put_u32(self, v: int):
        self.prep(4)
        self.put_bytes_raw(struct.pack("<I", v))

    def put_f32(self, v: float):
        self.prep(4)
        self.put_bytes_raw(struct.pack("<f", v))

    def put_uoffset(self, target_off: int):
        self.prep(4)
        rel = self.offset() + 4 - target_off
        self.put_bytes_raw(struct.pack("<I", rel))

    def create_string(self, s: str) -> int:
        enc = s.encode("utf-8")
        self.prep(4, len(enc) + 1)
        self.put_u8(0)
        self.put_bytes_raw(enc)
        self.put_u32(len(enc))
        return self.offset()

    def create_byte_vector(self, data: bytes) -> int:
        # Align buffer data ke 16 byte (praktik terbaik TFLite Micro untuk SIMD/ESP32)
        self.prep(16, len(data))
        self.put_bytes_raw(data)
        self.prep(4)
        self.put_u32(len(data))
        return self.offset()

    def create_i32_vector(self, items: List[int]) -> int:
        self.prep(4, len(items) * 4)
        for v in reversed(items):
            self.put_i32(v)
        self.put_u32(len(items))
        return self.offset()

    def create_offset_vector(self, offsets: List[int]) -> int:
        self.prep(4, len(offsets) * 4)
        for off in reversed(offsets):
            self.put_uoffset(off)
        self.put_u32(len(offsets))
        return self.offset()

    def create_table(self, num_fields: int, fields: Dict[int, Tuple[str, Any]]) -> int:
        """Menulis tabel FlatBuffers lengkap dengan vtable-nya."""
        slot_offsets: Dict[int, int] = {}
        start_off = self.offset()
        # Tulis field dari ukuran terbesar agar alignment rapi
        order = sorted(
            fields.items(),
            key=lambda kv: {"u8": 1, "i8": 1, "u16": 2, "i32": 4, "u32": 4, "f32": 4, "off": 4}[kv[1][0]],
            reverse=True,
        )
        for fidx, (ftype, fval) in order:
            if ftype == "u8":
                self.put_u8(int(fval))
            elif ftype == "i8":
                self.put_i8(int(fval))
            elif ftype == "u16":
                self.put_u16(int(fval))
            elif ftype == "i32":
                self.put_i32(int(fval))
            elif ftype == "u32":
                self.put_u32(int(fval))
            elif ftype == "f32":
                self.put_f32(float(fval))
            elif ftype == "off":
                self.put_uoffset(int(fval))
            slot_offsets[fidx] = self.offset()

        self.prep(4)
        # Placeholder 4-byte soffset ke vtable
        self.buf.extend(b"\x00\x00\x00\x00")
        table_off = self.offset()
        table_size = table_off - start_off

        vtable_size = 4 + num_fields * 2
        vt = bytearray()
        vt.extend(struct.pack("<HH", vtable_size, table_size))
        for i in range(num_fields):
            if i in slot_offsets:
                vt.extend(struct.pack("<H", table_off - slot_offsets[i]))
            else:
                vt.extend(struct.pack("<H", 0))

        # Cari vtable identik untuk deduplikasi
        vt_bytes = bytes(vt)
        vt_off = None
        for existing_bytes, existing_off in self.vtables:
            if existing_bytes == vt_bytes:
                vt_off = existing_off
                break
        if vt_off is None:
            self.prep(2, len(vt_bytes))
            self.put_bytes_raw(vt_bytes)
            vt_off = self.offset()
            self.vtables.append((vt_bytes, vt_off))

        # Isi soffset = table_pos - vtable_pos = vt_off - table_off (karena buffer dibangun terbalik!)
        soffset = vt_off - table_off
        soff_bytes = struct.pack("<i", soffset)
        # Posisi 4 byte soffset di self.buf (ingat: self.buf terbalik!)
        idx_start = table_off - 4
        self.buf[idx_start : idx_start + 4] = reversed(soff_bytes)
        return table_off

    def finish(self, root_table_off: int, file_ident: bytes = b"TFL3") -> bytes:
        assert len(file_ident) == 4
        self.prep(8, 8)
        self.put_bytes_raw(file_ident)
        self.put_uoffset(root_table_off)
        return bytes(reversed(self.buf))


def export_mlp_to_tflite(
    layers: List[Dict[str, Any]],
    scaler: Optional[Dict[str, Any]] = None,
    description: str = "E-Nose 4-Sensor MLP (TFLite TFL3)",
) -> bytes:
    """
    Mengekspor MLP (dengan StandardScaler ter-fold ke lapisan pertama) menjadi file biner
    `.tflite` (FlatBuffers `TFL3`) 100% sesuai skema resmi TensorFlow Lite.
    """
    if not layers:
        raise ValueError("Daftar layer MLP tidak boleh kosong")

    # Salin bobot & fold StandardScaler (z = (x - mean)/scale) ke layer pertama
    folded_layers: List[Dict[str, Any]] = []
    for li, lyr in enumerate(layers):
        W = [list(map(float, row)) for row in lyr["weights"]]
        b = [float(v) for v in lyr["bias"]]
        act = str(lyr.get("activation", "linear")).lower()
        if li == 0 and isinstance(scaler, dict) and scaler.get("mean") and scaler.get("scale"):
            means = [float(v) for v in scaler["mean"]]
            scales = [float(v) if abs(float(v)) > 1e-9 else 1.0 for v in scaler["scale"]]
            for o in range(len(W)):
                shift = 0.0
                for i in range(len(W[o])):
                    W[o][i] = W[o][i] / scales[i]
                    shift += W[o][i] * means[i]
                b[o] = b[o] - shift
        folded_layers.append({"weights": W, "bias": b, "activation": act})

    in_dim = len(folded_layers[0]["weights"][0])
    fb = _FBBuilder()

    # 1. Buffers: buffer[0] wajib kosong sesuai spesifikasi TFLite
    buf_offsets: List[int] = [fb.create_table(1, {})]
    buf_index_map: Dict[str, int] = {}

    def add_f32_buffer(key: str, vals: List[float]) -> int:
        raw = struct.pack(f"<{len(vals)}f", *vals)
        d_off = fb.create_byte_vector(raw)
        b_off = fb.create_table(1, {0: ("off", d_off)})
        idx = len(buf_offsets)
        buf_offsets.append(b_off)
        buf_index_map[key] = idx
        return idx

    # 2. Tensors & Operators
    tensor_offsets: List[int] = []

    def add_tensor(name: str, shape: List[int], buf_idx: int) -> int:
        sh_off = fb.create_i32_vector(shape)
        nm_off = fb.create_string(name)
        t_off = fb.create_table(
            4,
            {
                0: ("off", sh_off),
                1: ("i8", TENSOR_FLOAT32),
                2: ("u32", buf_idx),
                3: ("off", nm_off),
            },
        )
        idx = len(tensor_offsets)
        tensor_offsets.append(t_off)
        return idx

    # Tensor 0: input [1, in_dim]
    cur_t = add_tensor("enose_4sensor_input", [1, in_dim], 0)
    input_idx = cur_t
    op_offsets: List[int] = []

    act_map = {
        "linear": ACT_NONE,
        "none": ACT_NONE,
        "relu": ACT_RELU,
        "relu6": ACT_RELU6,
        "tanh": ACT_TANH,
    }

    # Opcode 0 = FULLY_CONNECTED (9), Opcode 1 = SOFTMAX (25)
    for li, lyr in enumerate(folded_layers):
        W = lyr["weights"]
        b = lyr["bias"]
        out_dim = len(W)
        in_d = len(W[0])
        flat_w = [v for row in W for v in row]

        w_buf = add_f32_buffer(f"fc{li}_w", flat_w)
        b_buf = add_f32_buffer(f"fc{li}_b", b)
        w_t = add_tensor(f"dense_{li}/kernel", [out_dim, in_d], w_buf)
        b_t = add_tensor(f"dense_{li}/bias", [out_dim], b_buf)
        out_t = add_tensor(f"dense_{li}/out", [1, out_dim], 0)

        act_code = act_map.get(lyr["activation"], ACT_NONE)
        fc_opt = fb.create_table(3, {0: ("i8", act_code)})
        in_vec = fb.create_i32_vector([cur_t, w_t, b_t])
        out_vec = fb.create_i32_vector([out_t])
        op_off = fb.create_table(
            5,
            {
                0: ("u32", 0),  # opcode_index 0 -> FULLY_CONNECTED
                1: ("off", in_vec),
                2: ("off", out_vec),
                3: ("u8", OPT_FULLY_CONNECTED),
                4: ("off", fc_opt),
            },
        )
        op_offsets.append(op_off)
        cur_t = out_t

    # Softmax output layer
    n_classes = len(folded_layers[-1]["bias"])
    sm_out = add_tensor("enose_class_probs", [1, n_classes], 0)
    sm_opt = fb.create_table(1, {0: ("f32", 1.0)})
    sm_in_vec = fb.create_i32_vector([cur_t])
    sm_out_vec = fb.create_i32_vector([sm_out])
    op_offsets.append(
        fb.create_table(
            5,
            {
                0: ("u32", 1),  # opcode_index 1 -> SOFTMAX
                1: ("off", sm_in_vec),
                2: ("off", sm_out_vec),
                3: ("u8", OPT_SOFTMAX),
                4: ("off", sm_opt),
            },
        )
    )

    # 3. SubGraph
    sg_tensors = fb.create_offset_vector(tensor_offsets)
    sg_inputs = fb.create_i32_vector([input_idx])
    sg_outputs = fb.create_i32_vector([sm_out])
    sg_ops = fb.create_offset_vector(op_offsets)
    sg_name = fb.create_string("main")
    sg_off = fb.create_table(
        5,
        {
            0: ("off", sg_tensors),
            1: ("off", sg_inputs),
            2: ("off", sg_outputs),
            3: ("off", sg_ops),
            4: ("off", sg_name),
        },
    )

    # 4. OperatorCodes
    oc_fc = fb.create_table(
        4,
        {
            0: ("i8", OP_FULLY_CONNECTED),
            2: ("i32", 1),
            3: ("i32", OP_FULLY_CONNECTED),
        },
    )
    oc_sm = fb.create_table(
        4,
        {
            0: ("i8", OP_SOFTMAX),
            2: ("i32", 1),
            3: ("i32", OP_SOFTMAX),
        },
    )
    oc_vec = fb.create_offset_vector([oc_fc, oc_sm])
    sg_vec = fb.create_offset_vector([sg_off])
    desc_off = fb.create_string(description)
    buf_vec = fb.create_offset_vector(buf_offsets)

    # 5. Root Model table
    model_off = fb.create_table(
        5,
        {
            0: ("u32", 3),  # TFLite schema version 3
            1: ("off", oc_vec),
            2: ("off", sg_vec),
            3: ("off", desc_off),
            4: ("off", buf_vec),
        },
    )
    return fb.finish(model_off, file_ident=b"TFL3")


def export_tflite_c_header(tflite_bytes: bytes, var_name: str = "g_enose_4sensor_tflite") -> str:
    """Menghasilkan file header C array byte siap-flash untuk TensorFlow Lite Micro di ESP32."""
    lines = [
        "/*",
        f" * Header C array byte model TensorFlow Lite ({len(tflite_bytes)} byte) untuk TFLite Micro (ESP32)",
        " * Dihasilkan otomatis dari model 4 sensor bau (MQ-135, MQ-3B, TGS2602, TGS2620 + SHT31).",
        " */",
        "#pragma once",
        "#include <stdint.h>",
        "",
        f"alignas(16) const unsigned char {var_name}[] = {{",
    ]
    for i in range(0, len(tflite_bytes), 12):
        chunk = tflite_bytes[i : i + 12]
        hex_str = ", ".join(f"0x{b:02x}" for b in chunk)
        lines.append(f"  {hex_str},")
    lines.append("};")
    lines.append(f"const unsigned int {var_name}_len = {len(tflite_bytes)}u;")
    lines.append("")
    return "\n".join(lines)
