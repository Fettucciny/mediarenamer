"""Read video resolution and codec straight from container headers.

Pure Python, no MediaInfo or ffprobe. Supports Matroska/WebM (EBML), MP4/MOV
(ISO BMFF), AVI (RIFF), RealMedia (.rm/.rmvb) and MPEG-TS/M2TS (whatever the
file extension says; the format is sniffed). Only a few small regions of
each file are read (headers, the track table, and ~1.5 MB at the start of the
first frame data), so it stays fast on network shares.

The encoder (x264 / x265 / XviD / DivX) is not stored in any header: those
encoders write a plain-text signature into the first frame, so it is found by
scanning the codec private data and the start of the frame data.
"""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass
from pathlib import Path

SCAN_BYTES = 1_500_000           # frame data scanned for encoder signatures
MAX_HEADER = 32 * 1024 * 1024    # never load a header structure bigger than this

_ENCODER_SIGS = ((b"x264 - core", "x264"), (b"x265 (build", "x265"),
                 (b"XviD", "xvid"), (b"DivX", "divx"))


@dataclass
class VideoInfo:
    container: str          # 'matroska' | 'mp4' | 'avi' | 'realmedia'
    codec: str              # 'AVC' | 'HEVC' | 'AV1' | 'VP9' | 'MPEG-4 Visual' | 'RV40' | ...
    width: int | None = None
    height: int | None = None
    interlaced: bool = False
    encoder: str = ""       # 'x264' | 'x265' | 'xvid' | 'divx' | ''


def read(path: Path) -> VideoInfo | None:
    """VideoInfo for the first video track, or None. Never raises."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
            f.seek(0)
            if head[:4] == b"\x1a\x45\xdf\xa3":
                return _matroska(f)
            if head[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide", b"skip", b"pnot"):
                return _mp4(f)
            if head[:4] == b"RIFF" and head[8:12] in (b"AVI ", b"AVIX"):
                return _avi(f)
            if head[:4] == b".RMF":
                return _realmedia(f)
            sync = f.read(200)
            f.seek(0)
            if len(sync) > 188 and sync[0] == 0x47 and sync[188] == 0x47:
                return _mpegts(f, 188, 0)
            if len(sync) > 196 and sync[4] == 0x47 and sync[196] == 0x47:
                return _mpegts(f, 192, 4)          # .m2ts: 4-byte timecode before each packet
    except Exception:
        pass
    return None


def _encoder_in(*blobs: bytes) -> str:
    for blob in blobs:
        for sig, name in _ENCODER_SIGS:
            if blob and sig in blob:
                return name
    return ""


def _file_size(f) -> int:
    pos = f.tell()
    f.seek(0, io.SEEK_END)
    size = f.tell()
    f.seek(pos)
    return size


# ------------------------------------------------------------------ Matroska

_EBML_SEGMENT, _EBML_SEEKHEAD, _EBML_TRACKS, _EBML_CLUSTER = 0x18538067, 0x114D9B74, 0x1654AE6B, 0x1F43B675
_MKV_CODECS = {
    "V_MPEG4/ISO/AVC": "AVC", "V_MPEGH/ISO/HEVC": "HEVC", "V_AV1": "AV1", "V_VP9": "VP9",
    "V_VP8": "VP8", "V_MPEG4/ISO/ASP": "MPEG-4 Visual", "V_MPEG4/ISO/SP": "MPEG-4 Visual",
    "V_MPEG4/ISO/AP": "MPEG-4 Visual", "V_MPEG2": "MPEG Video", "V_MPEG1": "MPEG Video",
    "V_MS/VFW/FOURCC": "", "V_REAL/RV40": "RV40", "V_REAL/RV30": "RV30",
    "V_THEORA": "Theora", "V_MPEGI/ISO/VVC": "VVC",
}


def _vint(buf: bytes, pos: int, keep_marker: bool) -> tuple[int, int, bool]:
    """EBML variable-length integer at buf[pos]: (value, length, is_unknown_size)."""
    first = buf[pos]
    length, mask = 1, 0x80
    while length <= 8 and not first & mask:
        mask >>= 1
        length += 1
    if length > 8 or pos + length > len(buf):
        raise ValueError("bad EBML vint")
    val = first if keep_marker else first & (mask - 1)
    for b in buf[pos + 1:pos + length]:
        val = (val << 8) | b
    unknown = not keep_marker and val == (1 << (7 * length)) - 1
    return val, length, unknown


def _ebml_children(buf: bytes, start: int = 0, end: int | None = None):
    """Yield (id, data_start, size) for elements in buf[start:end]."""
    end = len(buf) if end is None else end
    pos = start
    while pos < end:
        eid, n1, _ = _vint(buf, pos, True)
        size, n2, unknown = _vint(buf, pos + n1, False)
        data = pos + n1 + n2
        if unknown:
            size = end - data
        yield eid, data, size
        pos = data + size


def _uint(b: bytes) -> int:
    return int.from_bytes(b, "big") if b else 0


def _element_header(f) -> tuple[int, int, int, bool] | None:
    """Read one element header at the current file position:
    (id, size, data_start, unknown_size), or None at end of file."""
    pos = f.tell()
    raw = f.read(12)
    if len(raw) < 2:
        return None
    eid, n1, _ = _vint(raw, 0, True)
    size, n2, unknown = _vint(raw, n1, False)
    return eid, size, pos + n1 + n2, unknown


def _matroska(f) -> VideoInfo | None:
    file_size = _file_size(f)
    hdr = _element_header(f)                 # EBML header
    if hdr is None:
        return None
    f.seek(hdr[2] + hdr[1])
    seg = _element_header(f)
    while seg and seg[0] != _EBML_SEGMENT:   # tolerate stray top-level elements
        f.seek(seg[2] + seg[1])
        seg = _element_header(f)
    if seg is None:
        return None
    seg_data = seg[2]
    seg_end = file_size if seg[3] else min(file_size, seg_data + seg[1])

    tracks: bytes | None = None
    tracks_pos: int | None = None
    cluster_pos: int | None = None
    pos = seg_data
    for _ in range(256):
        if pos >= seg_end:
            break
        f.seek(pos)
        el = _element_header(f)
        if el is None:
            break
        eid, size, data, unknown = el
        if eid == _EBML_CLUSTER:
            cluster_pos = data
            break
        if unknown:
            break
        if eid == _EBML_TRACKS and size <= MAX_HEADER:
            f.seek(data)
            tracks = f.read(size)
        elif eid == _EBML_SEEKHEAD and size <= MAX_HEADER:
            f.seek(data)
            for seek_id, seek_pos in _seekhead(f.read(size)):
                if seek_id == _EBML_TRACKS:
                    tracks_pos = seg_data + seek_pos
                elif seek_id == _EBML_CLUSTER and cluster_pos is None:
                    cluster_pos = seg_data + seek_pos
        pos = data + size
        if tracks is not None and cluster_pos is not None:
            break

    if tracks is None and tracks_pos is not None:
        f.seek(tracks_pos)
        el = _element_header(f)
        if el and el[0] == _EBML_TRACKS and el[1] <= MAX_HEADER:
            f.seek(el[2])
            tracks = f.read(el[1])
    if tracks is None:
        return None

    info = _mkv_video_track(tracks)
    if info is None:
        return None
    info, private = info
    frames = b""
    if cluster_pos is not None:
        f.seek(cluster_pos)
        frames = f.read(SCAN_BYTES)
    info.encoder = _encoder_in(private, frames)
    return info


def _seekhead(buf: bytes):
    for eid, data, size in _ebml_children(buf):
        if eid != 0x4DBB:                    # Seek
            continue
        sid, spos = None, None
        for cid, cdata, csize in _ebml_children(buf, data, data + size):
            if cid == 0x53AB:                # SeekID (raw element id bytes)
                sid = _uint(buf[cdata:cdata + csize])
            elif cid == 0x53AC:              # SeekPosition
                spos = _uint(buf[cdata:cdata + csize])
        if sid is not None and spos is not None:
            yield sid, spos


def _mkv_video_track(tracks: bytes) -> tuple[VideoInfo, bytes] | None:
    for eid, data, size in _ebml_children(tracks):
        if eid != 0xAE:                      # TrackEntry
            continue
        ttype, codec_id, private = 0, "", b""
        width = height = None
        interlaced = False
        for cid, cdata, csize in _ebml_children(tracks, data, data + size):
            val = tracks[cdata:cdata + csize]
            if cid == 0x83:                  # TrackType (1 = video)
                ttype = _uint(val)
            elif cid == 0x86:                # CodecID
                codec_id = val.decode("ascii", "replace").rstrip("\x00")
            elif cid == 0x63A2:              # CodecPrivate
                private = val
            elif cid == 0xE0:                # Video
                for vid, vdata, vsize in _ebml_children(tracks, cdata, cdata + csize):
                    v = tracks[vdata:vdata + vsize]
                    if vid == 0xB0:          # PixelWidth
                        width = _uint(v)
                    elif vid == 0xBA:        # PixelHeight
                        height = _uint(v)
                    elif vid == 0x9A:        # FlagInterlaced (1 = interlaced)
                        interlaced = _uint(v) == 1
        if ttype != 1:
            continue
        codec = _MKV_CODECS.get(codec_id, codec_id.removeprefix("V_"))
        if codec_id == "V_MS/VFW/FOURCC" and len(private) >= 20:
            codec = _fourcc_codec(private[16:20])
        return VideoInfo("matroska", codec, width, height, interlaced), private
    return None


# ------------------------------------------------------------------ MP4 / MOV

_MP4_CODECS = {
    b"avc1": "AVC", b"avc3": "AVC", b"hvc1": "HEVC", b"hev1": "HEVC", b"dvh1": "HEVC",
    b"dvhe": "HEVC", b"dva1": "AVC", b"dvav": "AVC", b"av01": "AV1", b"vp09": "VP9",
    b"vp08": "VP8", b"mp4v": "MPEG-4 Visual", b"vvc1": "VVC", b"vvi1": "VVC",
    b"apcn": "ProRes", b"apch": "ProRes", b"apcs": "ProRes", b"apco": "ProRes",
    b"ap4h": "ProRes", b"jpeg": "JPEG", b"mjpa": "JPEG", b"s263": "H.263", b"h263": "H.263",
}
_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts"}


def _boxes(buf: bytes, start: int = 0, end: int | None = None):
    """Yield (type, payload_start, payload_end) for ISO BMFF boxes in buf."""
    end = len(buf) if end is None else end
    pos = start
    while pos + 8 <= end:
        size, btype = struct.unpack(">I4s", buf[pos:pos + 8])
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                return
            size = struct.unpack(">Q", buf[pos + 8:pos + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr:
            return
        yield btype, pos + hdr, min(end, pos + size)
        pos += size


def _mp4(f) -> VideoInfo | None:
    file_size = _file_size(f)
    moov: bytes | None = None
    mdat_pos: int | None = None
    pos = 0
    for _ in range(64):
        if pos + 8 > file_size:
            break
        f.seek(pos)
        raw = f.read(16)
        size, btype = struct.unpack(">I4s", raw[:8])
        hdr = 8
        if size == 1:
            size, hdr = struct.unpack(">Q", raw[8:16])[0], 16
        elif size == 0:
            size = file_size - pos
        if size < hdr:
            break
        if btype == b"moov" and size <= MAX_HEADER:
            f.seek(pos + hdr)
            moov = f.read(size - hdr)
        elif btype == b"mdat" and mdat_pos is None:
            mdat_pos = pos + hdr
        if moov is not None and mdat_pos is not None:
            break
        pos += size
    if moov is None:
        return None

    for btype, ts, te in _boxes(moov):
        if btype != b"trak":
            continue
        found = _mp4_video_trak(moov, ts, te)
        if found is None:
            continue
        info, private = found
        frames = b""
        if mdat_pos is not None:
            f.seek(mdat_pos)
            frames = f.read(SCAN_BYTES)
        info.encoder = _encoder_in(private, frames)
        return info
    return None


def _find(buf: bytes, start: int, end: int, path: list[bytes]) -> tuple[int, int] | None:
    for btype, s, e in _boxes(buf, start, end):
        if btype == path[0]:
            return (s, e) if len(path) == 1 else _find(buf, s, e, path[1:])
    return None


def _mp4_video_trak(buf: bytes, start: int, end: int) -> tuple[VideoInfo, bytes] | None:
    hdlr = _find(buf, start, end, [b"mdia", b"hdlr"])
    if hdlr is None or buf[hdlr[0] + 8:hdlr[0] + 12] != b"vide":
        return None
    stsd = _find(buf, start, end, [b"mdia", b"minf", b"stbl", b"stsd"])
    if stsd is None:
        return None
    s, e = stsd
    entries = s + 8                          # version/flags + entry_count
    for etype, es, ee in _boxes(buf, entries, e):
        codec = _MP4_CODECS.get(etype, etype.decode("latin-1").strip())
        width = height = None
        if es + 28 <= ee:
            # SampleEntry (8) + VisualSampleEntry pre_defined/reserved (16), then width, height
            width, height = struct.unpack(">HH", buf[es + 24:es + 28])
        private = buf[es + 78:ee] if es + 78 < ee else b""   # avcC / hvcC / esds ...
        # the 32-byte compressorname field sometimes names the encoder too
        private = buf[es + 42:es + 74] + private
        return VideoInfo("mp4", codec, width or None, height or None), private
    return None


# ------------------------------------------------------------------ AVI

_FOURCC = {
    "XVID": ("MPEG-4 Visual", "xvid"), "DIVX": ("MPEG-4 Visual", "divx"),
    "DX50": ("MPEG-4 Visual", "divx"), "DIV3": ("MPEG-4 Visual", "divx"),
    "DIV4": ("MPEG-4 Visual", "divx"), "DIV5": ("MPEG-4 Visual", "divx"),
    "FMP4": ("MPEG-4 Visual", ""), "MP4V": ("MPEG-4 Visual", ""),
    "H264": ("AVC", ""), "X264": ("AVC", "x264"), "AVC1": ("AVC", ""),
    "HEVC": ("HEVC", ""), "H265": ("HEVC", ""), "X265": ("HEVC", "x265"),
    "WMV3": ("VC-1", ""), "WVC1": ("VC-1", ""), "MJPG": ("JPEG", ""),
    "MPG2": ("MPEG Video", ""),
    "DVSD": ("DV", ""), "DV25": ("DV", ""), "DV50": ("DV", ""), "DVHD": ("DV", ""),
    "DVSL": ("DV", ""), "CDVC": ("DV", ""), "DVH1": ("DV", ""),
}


def _fourcc_codec(raw: bytes) -> str:
    fcc = raw.decode("latin-1").upper().strip("\x00 ")
    return _FOURCC.get(fcc, (fcc, ""))[0]


def _avi(f) -> VideoInfo | None:
    head = f.read(262_144)                   # hdrl lives in the first few KB
    pos = head.find(b"strh")
    while pos != -1 and pos + 16 <= len(head):
        if head[pos + 8:pos + 12] == b"vids":
            strf = head.find(b"strf", pos)
            if strf == -1 or strf + 8 + 20 > len(head):
                return None
            bih = strf + 8                   # BITMAPINFOHEADER
            width, height = struct.unpack("<ii", head[bih + 4:bih + 12])
            bih_fcc = head[bih + 16:bih + 20].decode("latin-1").upper().strip("\x00 ")
            strh_fcc = head[pos + 12:pos + 16].decode("latin-1").upper().strip("\x00 ")
            fcc = next((c for c in (bih_fcc, strh_fcc) if c in _FOURCC), bih_fcc or strh_fcc)
            codec, enc = _FOURCC.get(fcc, (fcc, ""))
            movi = head.find(b"movi")
            frames = b""
            if movi != -1:
                f.seek(movi)
                frames = f.read(SCAN_BYTES)
            return VideoInfo("avi", codec, abs(width) or None, abs(height) or None,
                             encoder=_encoder_in(frames) or enc)
        pos = head.find(b"strh", pos + 4)
    return None


# ------------------------------------------------------------------ RealMedia

def _realmedia(f) -> VideoInfo | None:
    head = f.read(262_144)
    pos = 0
    while pos + 10 <= len(head):
        cid = head[pos:pos + 4]
        size = struct.unpack(">I", head[pos + 4:pos + 8])[0]
        if cid == b"DATA" or size < 10:
            break
        if cid == b"MDPR":
            body = head[pos + 10:pos + size]
            vido = body.find(b"VIDO")
            if vido != -1 and vido + 12 <= len(body):
                fcc = body[vido + 4:vido + 8].decode("latin-1")
                width, height = struct.unpack(">HH", body[vido + 8:vido + 12])
                return VideoInfo("realmedia", fcc, width or None, height or None)
        pos += size
    return None


# ------------------------------------------------------------------ MPEG-TS

_TS_CODECS = {0x1B: "AVC", 0x24: "HEVC", 0x01: "MPEG Video", 0x02: "MPEG Video",
              0x10: "MPEG-4 Visual", 0xEA: "VC-1", 0x33: "VVC", 0x20: "AVC"}
TS_SCAN = 4_000_000


def _mpegts(f, packet: int, offset: int) -> VideoInfo | None:
    data = f.read(TS_SCAN)
    pmt_pid = video_pid = None
    codec = ""
    sections: dict[int, bytes] = {}
    es = bytearray()
    for pos in range(offset, len(data) - 187, packet):
        pkt = data[pos:pos + 188]
        if pkt[0] != 0x47:
            continue
        pusi = bool(pkt[1] & 0x40)
        pid = ((pkt[1] & 0x1F) << 8) | pkt[2]
        afc = (pkt[3] >> 4) & 3
        start = 4
        if afc in (2, 3):
            start += 1 + pkt[4]
        if afc == 2 or start >= 188:
            continue
        payload = pkt[start:]
        if pid == 0 and pmt_pid is None and pusi:
            sec = payload[1 + payload[0]:]                 # skip pointer_field
            length = ((sec[1] & 0x0F) << 8) | sec[2]
            progs = sec[8:3 + length - 4]
            for i in range(0, len(progs) - 3, 4):
                if (progs[i] << 8 | progs[i + 1]) != 0:   # program 0 is the network PID
                    pmt_pid = ((progs[i + 2] & 0x1F) << 8) | progs[i + 3]
                    break
        elif pid == pmt_pid and video_pid is None:
            if pusi:
                sections[pid] = bytes(payload[1 + payload[0]:])
            elif pid in sections:
                sections[pid] += payload
            sec = sections.get(pid, b"")
            if len(sec) < 12:
                continue
            length = ((sec[1] & 0x0F) << 8) | sec[2]
            if len(sec) < 3 + length:
                continue
            i = 12 + (((sec[10] & 0x0F) << 8) | sec[11])     # skip program_info
            end = 3 + length - 4
            while i + 5 <= end:
                stype = sec[i]
                epid = ((sec[i + 1] & 0x1F) << 8) | sec[i + 2]
                info_len = ((sec[i + 3] & 0x0F) << 8) | sec[i + 4]
                if stype in _TS_CODECS:
                    video_pid, codec = epid, _TS_CODECS[stype]
                    break
                i += 5 + info_len
        elif pid == video_pid:
            es += payload
    if video_pid is None:
        return None
    es_bytes = bytes(es)
    info = VideoInfo("mpegts", codec)
    size = _sps_size(es_bytes, codec)
    if size:
        info.width, info.height, info.interlaced = size
    info.encoder = _encoder_in(es_bytes)
    return info


# ------------------------------------------------------------------ H.264 / H.265 SPS

class _Bits:
    def __init__(self, data: bytes) -> None:
        self.d, self.p = data, 0

    def u(self, n: int) -> int:
        v = 0
        for _ in range(n):
            byte = self.d[self.p >> 3]
            v = (v << 1) | ((byte >> (7 - (self.p & 7))) & 1)
            self.p += 1
        return v

    def ue(self) -> int:
        zeros = 0
        while self.u(1) == 0:
            zeros += 1
            if zeros > 31:
                raise ValueError("bad exp-golomb")
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self) -> int:
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


def _rbsp(nal: bytes) -> bytes:
    """Remove emulation-prevention bytes (00 00 03 -> 00 00)."""
    out, zeros = bytearray(), 0
    for b in nal:
        if zeros >= 2 and b == 3:
            zeros = 0
            continue
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _nal_units(es: bytes):
    """Yield NAL units from an Annex-B byte stream (00 00 01 start codes)."""
    starts = []
    i = es.find(b"\x00\x00\x01")
    while i != -1:
        starts.append(i + 3)
        i = es.find(b"\x00\x00\x01", i + 3)
    for a, b in zip(starts, starts[1:] + [len(es)]):
        yield es[a:b]


def _sps_size(es: bytes, codec: str) -> tuple[int, int, bool] | None:
    for nal in _nal_units(es):
        if not nal:
            continue
        try:
            if codec == "AVC" and nal[0] & 0x1F == 7:
                return _avc_sps(_rbsp(nal[1:200]))
            if codec == "HEVC" and len(nal) > 2 and (nal[0] >> 1) & 0x3F == 33:
                return _hevc_sps(_rbsp(nal[2:200]))
        except (IndexError, ValueError):
            continue
    return None


_SUB_WH = {0: (1, 1), 1: (2, 2), 2: (2, 1), 3: (1, 1)}   # chroma_format_idc -> SubWidthC, SubHeightC


def _avc_sps(d: bytes) -> tuple[int, int, bool]:
    b = _Bits(d)
    profile = b.u(8)
    b.u(16)                                      # constraint flags, level_idc
    b.ue()                                       # seq_parameter_set_id
    chroma = 1
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135):
        chroma = b.ue()
        if chroma == 3:
            b.u(1)
        b.ue()
        b.ue()                                   # bit depths
        b.u(1)
        if b.u(1):                               # seq_scaling_matrix_present
            for i in range(8 if chroma != 3 else 12):
                if b.u(1):
                    last = nxt = 8
                    for _ in range(16 if i < 6 else 64):
                        if nxt:
                            nxt = (last + b.se() + 256) % 256
                        last = nxt or last
    b.ue()                                       # log2_max_frame_num_minus4
    poc = b.ue()
    if poc == 0:
        b.ue()
    elif poc == 1:
        b.u(1)
        b.se()
        b.se()
        for _ in range(b.ue()):
            b.se()
    b.ue()
    b.u(1)                                       # max_num_ref_frames, gaps
    w_mbs, h_units = b.ue() + 1, b.ue() + 1
    frame_mbs_only = b.u(1)
    if not frame_mbs_only:
        b.u(1)
    b.u(1)                                       # direct_8x8_inference
    cl = cr = ct = cb = 0
    if b.u(1):                                   # frame_cropping
        cl, cr, ct, cb = b.ue(), b.ue(), b.ue(), b.ue()
    sw, sh = _SUB_WH.get(chroma, (2, 2)) if chroma else (1, 1)
    width = w_mbs * 16 - (cl + cr) * sw
    height = (2 - frame_mbs_only) * h_units * 16 - (ct + cb) * sh * (2 - frame_mbs_only)
    return width, height, not frame_mbs_only


def _hevc_sps(d: bytes) -> tuple[int, int, bool]:
    b = _Bits(d)
    b.u(4)
    max_sub = b.u(3)
    b.u(1)
    b.u(88)                                      # general profile space/tier/idc/flags
    b.u(8)                                       # general_level_idc
    present = [(b.u(1), b.u(1)) for _ in range(max_sub)]
    if max_sub > 0:
        for _ in range(max_sub, 8):
            b.u(2)
    for prof, lev in present:
        if prof:
            b.u(88)
        if lev:
            b.u(8)
    b.ue()                                       # sps_seq_parameter_set_id
    chroma = b.ue()
    if chroma == 3:
        b.u(1)
    width, height = b.ue(), b.ue()
    if b.u(1):                                   # conformance_window_flag
        sw, sh = _SUB_WH.get(chroma, (1, 1))
        cl, cr, ct, cb = b.ue(), b.ue(), b.ue(), b.ue()
        width -= (cl + cr) * sw
        height -= (ct + cb) * sh
    return width, height, False
