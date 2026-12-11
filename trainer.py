#!/usr/bin/env python3
"""
PUKEY GODDESS SHOT TRICK Trainer (Drunken Goddess Reflux, Steam AppID 4150720)
Engine: Unreal Engine 5.8, modulo nativo "Bacchus" (/Script/Bacchus.*)

Abordagem SEM offsets inventados:
 1) Save Editor sobre os .sav reais (GVAS UE5.8):
      %LOCALAPPDATA%\\Low\\AllianceArts\\PUKEY_GODDESS_SHOT_TRICK\\GameData.sav
      %LOCALAPPDATA%\\Low\\AllianceArts\\PUKEY_GODDESS_SHOT_TRICK\\SystemData.sav
    Classes: BCS_SaveGame / BCS_SystemSaveGame.
 2) Config editor sobre GameUserSettings.ini (secao /Script/Bacchus.BCS_GameUserSettings)
 3) Memory Scanner (ctypes + numpy) para variaveis em tempo de jogo,
    cujos nomes reais foram extraidos do exe:
      CurrentAlcohol / AlcoholMax (jogador), FamCurrentAlcohol / FamAlcoholMax (Femme Soule),
      TotalTP / IsGodModeTP, CurrentRound / CurrentRoundIndex, Coins (em jogo), etc.
    O scanner nao usa offset fixo: voce encontra o endereco como no Cheat Engine,
    porque objetos UE se movem (GC) e enderecos mudam a cada execucao.

Uso CLI (testavel sem GUI):
  python trainer.py --dump-save
  python trainer.py --selftest
  python trainer.py --set-int Coins=999999          (aplica no save real, com backup)
GUI:
  python trainer.py
"""
import os
import sys
import struct
import json
import time
import threading
import shutil
import zipfile
import datetime

# ---------------------------------------------------------------- paths -----
GAME_DIR_CANDIDATES = [
    r"D:\Program Files (x86)\Steam\steamapps\common\PUKEY_GODDESS_SHOT_TRICK",
]
GAME_PROCESS_NAMES = [
    "PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe",
    "PUKEY_GODDESS_SHOT_TRICK.exe",
]
STEAM_URI = "steam://rungameid/4150720"

LOCALAPPDATA = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
SAVE_DIR = os.path.join(os.path.dirname(LOCALAPPDATA), "LocalLow", "AllianceArts", "PUKEY_GODDESS_SHOT_TRICK")
GAMEDATA_PATH = os.path.join(SAVE_DIR, "GameData.sav")
SYSTEMDATA_PATH = os.path.join(SAVE_DIR, "SystemData.sav")
CONFIG_PATH = os.path.join(
    LOCALAPPDATA, "PUKEY_GODDESS_SHOT_TRICK", "Saved", "Config", "Windows", "GameUserSettings.ini"
)

# Listas reais (extraidas do utoc/save do usuario):
DRINK_IDS_ALL = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120]  # DA_Drink_0010..0120
ENDING_IDS_PRESET = [1, 2, 3, 4, 5, 6, 7, 8, 9]  # editavel; save atual tinha [1]
SOUL_NAMES_KNOWN = [
    "SOULS_UNIQUE_GLUTTONY01", "SOULS_UNIQUE_DAREKA01", "SOULS_UNIQUE_WRATH01",
    "SOULS_UNIQUE_SLOTH01", "SOULS_SPECIAL_SILVER01", "SOULS_UNIQUE_CHARITY01",
    "SOULS_UNIQUE_PRIDE01", "SOULS_UNIQUE_ICE01", "SOULS_UNIQUE_SLOTH02",
    "SOULS_UNIQUE_PRIDE02", "SOULS_COMMON_BLESSED01",
]  # exatamente as 11 presentes no GameData.sav do usuario
KEY_IDS_PRESET = ["KEY_SILVER", "KEY_GOLD", "KEY_GODDESS"]

INT_FIELDS = [
    "Coins", "AlcoholMax", "PersistentAlcoholMaxBonus", "PlayerLevel", "TotalXP",
    "GameLevel", "ClearRoundIndex", "LevelWinCount", "InitialActiveTrickCount",
]

# ------------------------------------------------------------- GVAS parse ---
def _i32(d, o):
    return struct.unpack_from("<i", d, o)[0]

def read_fstr(d, o):
    n = _i32(d, o); o += 4
    if n > 0:
        s = d[o:o + n - 1].decode("utf-8", "ignore"); o += n
    elif n < 0:
        s = d[o:o - 2 * n].decode("utf-16-le", "ignore"); o += -2 * n
    else:
        s = ""
    return s, o

def write_fstr(s):
    b = s.encode("utf-8") + b"\x00"
    return struct.pack("<i", len(b)) + b

class Prop:
    __slots__ = ("name", "type", "inners", "size", "size_off", "pre", "pre_off",
                 "payload_start", "payload_end", "tag_start")
    def __repr__(self):
        return f"<{self.name}:{self.type} size={self.size}>"

class GvasModel:
    def __init__(self, data):
        self.data = data
        idx = data.find(b"/Script/Bacchus.BCS_")
        if idx < 0:
            raise ValueError("Classe Bacchus nao encontrada no cabecalho GVAS")
        self.cls, after = read_fstr(data, idx - 4)
        # 1 byte separador (0x00) apos a classe nos dois saves reais; valida por tentativa
        self.props_start = None
        for skip in (1, 0):
            o = after + skip
            try:
                nm, _ = read_fstr(data, o)
                if nm and all(32 <= ord(c) < 127 for c in nm):
                    self.props_start = o; break
            except Exception:
                continue
        if self.props_start is None:
            raise ValueError("Nao foi possivel localizar o inicio das propriedades")
        self.props = []
        self.by_name = {}
        off = self.props_start
        while True:
            if off + 4 > len(data):
                raise ValueError(f"EOF inesperado ao ler propriedade em {off}")
            tag_start = off
            name, off = read_fstr(data, off)
            if name == "None":
                self.terminator_off = tag_start
                self.trailing = data[off:]
                break
            typ, off = read_fstr(data, off)
            inner_count = _i32(data, off); off += 4
            if inner_count < 0 or inner_count > 8:
                raise ValueError(f"innerCount invalido ({inner_count}) em {name}")
            inners = []
            for _ in range(inner_count):
                itype, off = read_fstr(data, off)
                extra = _i32(data, off); off += 4
                pkg = None
                if extra == 1:
                    pkg, off = read_fstr(data, off)
                elif extra != 0:
                    raise ValueError(f"inner extra invalido ({extra}) em {name}/{itype}")
                inners.append((itype, extra, pkg))
            if typ == "StructProperty":
                # StructProperty (UE5.8 neste save) tem um i32 extra antes do Size
                off += 4
            size_off = off; size = _i32(data, off); off += 4
            if size < 0 or size > 10_000_000:
                raise ValueError(f"Size invalido ({size}) em {name}")
            pre_off = off; pre = data[off]; off += 1
            p = Prop()
            p.name, p.type, p.inners = name, typ, inners
            p.size, p.size_off, p.pre, p.pre_off = size, size_off, pre, pre_off
            p.payload_start, p.payload_end, p.tag_start = off, off + size, tag_start
            off += size
            if off > len(data):
                raise ValueError(f"Payload de {name} ultrapassa o arquivo")
            self.props.append(p)
            self.by_name[name] = p

    # ---------------------------------------------------------- decode ----
    def decode(self, p: Prop):
        d = self.data
        pl = d[p.payload_start:p.payload_end]
        if p.type == "IntProperty":
            return struct.unpack("<i", pl[:4])[0]
        if p.type == "BoolProperty":
            # Neste build UE5.8: size=0 e o byte apos Size codifica o valor (0x10=True, 0x00=False).
            if p.size == 0:
                return p.pre == 0x10
            return pl[0] != 0
        if p.type == "StrProperty":
            return read_fstr(pl, 0)[0]
        if p.type == "ArrayProperty":
            elem = p.inners[0][0] if p.inners else "?"
            count = _i32(pl, 0)
            if elem == "IntProperty":
                return [struct.unpack_from("<i", pl, 4 + 4 * i)[0] for i in range(count)]
            if elem == "NameProperty":
                out, o = [], 4
                for _ in range(count):
                    s, o = read_fstr(pl, o); out.append(s)
                return out
            return {"opaque_elem": elem, "count": count, "hex": pl.hex()}
        if p.type == "MapProperty":
            kt = p.inners[0][0]; vt = p.inners[1][0]
            prefix = _i32(pl, 0); count = _i32(pl, 4); o = 8
            out = {}
            for _ in range(count):
                if kt == "IntProperty":
                    k = struct.unpack_from("<i", pl, o)[0]; o += 4
                else:
                    k, o = read_fstr(pl, o)
                if vt == "IntProperty":
                    v = struct.unpack_from("<i", pl, o)[0]; o += 4
                elif vt == "NameProperty":
                    v, o = read_fstr(pl, o)
                else:
                    v = pl[o:o + 4].hex(); o += 4
                out[k] = v
            return {"_prefix": prefix, "entries": out}
        if p.type == "StructProperty":
            return {"struct": p.inners[0][0] if p.inners else "?", "size": p.size, "opaque": True}
        return {"raw_hex": pl.hex()}

    def value(self, name):
        return self.decode(self.by_name[name])

    def value_or(self, name, default=None):
        # O jogo pode omitir campos do .sav conforme o progresso; nunca quebrar por isso
        if name not in self.by_name:
            return default
        return self.decode(self.by_name[name])

    def dump_dict(self):
        out = {"class": self.cls, "file_size": len(self.data)}
        for p in self.props:
            out[p.name] = self.decode(p)
        return out

    # ---------------------------------------------------------- edits -----
    def _check_reparse(self, new_data: bytes):
        m2 = GvasModel(new_data)
        if m2.trailing != self.trailing:
            raise ValueError("Trailing bytes alterados apos edicao (abortando)")
        if new_data[:m2.props_start] != self.data[:self.props_start]:
            raise ValueError("Cabecalho alterado apos edicao (abortando)")
        return m2

    def set_int(self, name, value: int) -> bytes:
        p = self.by_name[name]
        assert p.type == "IntProperty" and p.size == 4, f"{name} nao e IntProperty"
        ba = bytearray(self.data)
        struct.pack_into("<i", ba, p.payload_start, int(value))
        return bytes(ba)

    def set_bool(self, name, value: bool) -> bytes:
        p = self.by_name[name]
        assert p.type == "BoolProperty", f"{name} nao e BoolProperty"
        ba = bytearray(self.data)
        if p.size == 0:
            ba[p.pre_off] = 0x10 if value else 0x00
        else:
            ba[p.payload_start] = 1 if value else 0
        return bytes(ba)

    def _replace_payload(self, data: bytes, p: Prop, new_payload: bytes) -> bytes:
        out = bytearray(data[:p.payload_start] + new_payload + data[p.payload_end:])
        struct.pack_into("<i", out, p.size_off, len(new_payload))
        return bytes(out)

    def set_int_array(self, name, values) -> bytes:
        p = self.by_name[name]
        assert p.type == "ArrayProperty" and p.inners[0][0] == "IntProperty"
        pl = struct.pack("<i", len(values)) + b"".join(struct.pack("<i", int(v)) for v in values)
        return self._replace_payload(self.data, p, pl)

    def set_name_array(self, name, values) -> bytes:
        p = self.by_name[name]
        assert p.type == "ArrayProperty" and p.inners[0][0] == "NameProperty"
        pl = struct.pack("<i", len(values)) + b"".join(write_fstr(str(v)) for v in values)
        return self._replace_payload(self.data, p, pl)

    def _map_prefix(self, p: Prop) -> int:
        return _i32(self.data, p.payload_start)

    def set_int_int_map(self, name, entries: dict) -> bytes:
        p = self.by_name[name]
        assert p.type == "MapProperty"
        pl = struct.pack("<i", self._map_prefix(p)) + struct.pack("<i", len(entries))
        for k, v in entries.items():
            pl += struct.pack("<i", int(k)) + struct.pack("<i", int(v))
        return self._replace_payload(self.data, p, pl)

    def set_name_int_map(self, name, entries: dict) -> bytes:
        p = self.by_name[name]
        assert p.type == "MapProperty"
        pl = struct.pack("<i", self._map_prefix(p)) + struct.pack("<i", len(entries))
        for k, v in entries.items():
            pl += write_fstr(str(k)) + struct.pack("<i", int(v))
        return self._replace_payload(self.data, p, pl)

def load_model(path):
    with open(path, "rb") as f:
        return GvasModel(f.read())

def backup_file(path, suffix=".bak"):
    if not os.path.exists(path):
        return None
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = f"{path}.{ts}{suffix}"
    shutil.copy2(path, dst)
    return dst

def save_bytes(path, data: bytes, make_backup=True):
    bak = backup_file(path) if make_backup else None
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return bak

def latest_backup(path):
    d = os.path.dirname(path); base = os.path.basename(path)
    cands = []
    if os.path.isdir(d):
        for fn in os.listdir(d):
            if fn.startswith(base + ".") and fn.endswith(".bak"):
                cands.append(os.path.join(d, fn))
    return max(cands, key=os.path.getmtime) if cands else None

# ------------------------------------------------------------ selftest ------
def selftest(base_path=GAMEDATA_PATH, verbose=True):
    orig = open(base_path, "rb").read()
    m = GvasModel(orig)
    def log(*a):
        if verbose: print(*a)
    log(f"[selftest] classe={m.cls} props={len(m.props)} trailing={m.trailing.hex()}")
    sentinel = m.value_or("PlayerLevel", 0)
    struct_before = orig[m.by_name["SearchState"].payload_start:m.by_name["SearchState"].payload_end] if "SearchState" in m.by_name else b""
    data = orig
    # Int edits (campos podem estar ausentes em saves avancados: pula os que faltam)
    for nm, val in [("Coins", 999999), ("AlcoholMax", 777), ("PersistentAlcoholMaxBonus", 555)]:
        if nm not in GvasModel(data).by_name:
            log(f"[selftest] int {nm} pulado (ausente neste save)")
            continue
        data = GvasModel(data).set_int(nm, val)
        mm = GvasModel(data)
        assert mm.value(nm) == val, nm
        assert mm.value_or("PlayerLevel", 0) == sentinel
    log("[selftest] ints OK (presentes), PlayerLevel intacto")
    # Bool toggle on/off (campo pode estar ausente em saves mais avancados)
    if "bHasWonAgainstFam" in GvasModel(data).by_name:
        cur = GvasModel(data).value("bHasWonAgainstFam")
        data = GvasModel(data).set_bool("bHasWonAgainstFam", not cur)
        assert GvasModel(data).value("bHasWonAgainstFam") == (not cur)
        data = GvasModel(data).set_bool("bHasWonAgainstFam", cur)
        assert GvasModel(data).value("bHasWonAgainstFam") == cur
        log("[selftest] bool OK (byte 0x10/0x00)")
    else:
        log("[selftest] bool pulado (campo ausente neste save)")
    # Int array
    data = GvasModel(data).set_int_array("UnlockedDrinkIDs", DRINK_IDS_ALL)
    assert GvasModel(data).value("UnlockedDrinkIDs") == DRINK_IDS_ALL
    data = GvasModel(data).set_int_array("AchievedEndingIDs", ENDING_IDS_PRESET)
    assert GvasModel(data).value("AchievedEndingIDs") == ENDING_IDS_PRESET
    log("[selftest] arrays de int OK")
    # Name array (pula se o jogo omitiu o campo neste save)
    if "OwnedKeyItemIDs" in GvasModel(data).by_name:
        cur_keys = GvasModel(data).value("OwnedKeyItemIDs")
        new_keys = list(dict.fromkeys(list(cur_keys) + ["KEY_GOLD", "KEY_GODDESS"]))
        data = GvasModel(data).set_name_array("OwnedKeyItemIDs", new_keys)
        assert GvasModel(data).value("OwnedKeyItemIDs") == new_keys
        log(f"[selftest] array de nomes OK {new_keys}")
    else:
        log("[selftest] array de nomes pulado (OwnedKeyItemIDs ausente)")
    # Maps (pula os ausentes)
    if "EachRoundWinCounts" in GvasModel(data).by_name:
        data = GvasModel(data).set_int_int_map("EachRoundWinCounts", {1: 3, 2: 2})
        assert GvasModel(data).value("EachRoundWinCounts")["entries"] == {1: 3, 2: 2}
    if "AcquiredSoulCounts" in GvasModel(data).by_name:
        souls = {k: 1 for k in SOUL_NAMES_KNOWN}
        data = GvasModel(data).set_name_int_map("AcquiredSoulCounts", souls)
        assert GvasModel(data).value("AcquiredSoulCounts")["entries"] == souls
    log("[selftest] maps int->int e nome->int OK (presentes)")
    # Struct opaco + header intactos
    mm = GvasModel(data)
    assert data[:mm.props_start] == orig[:mm.props_start], "header mudou"
    if "SearchState" in mm.by_name and struct_before:
        sp = mm.by_name["SearchState"]
        assert data[sp.payload_start:sp.payload_end] == struct_before, "struct SearchState mudou"
    assert mm.trailing == m.trailing
    log("[selftest] header + struct opaco intactos; trailing OK")
    # SystemData tambem parseia ate o fim
    if os.path.exists(SYSTEMDATA_PATH):
        ms = load_model(SYSTEMDATA_PATH)
        log(f"[selftest] SystemData classe={ms.cls} props={[p.name for p in ms.props]} CultureName={ms.value_or('CultureName')}")
        assert ms.value_or("CultureName") == "pt-BR"
    log("[selftest] PASS")
    return True

# ---------------------------------------------------------- ini config ------
def read_ini_section(path, section):
    out = {}
    if not os.path.exists(path):
        return out
    cur = None
    for line in open(path, encoding="utf-8", errors="ignore"):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
        elif cur == section and "=" in s and not s.startswith(";"):
            k, v = s.split("=", 1); out[k.strip()] = v.strip()
    return out

def write_ini_keys(path, section, updates: dict):
    """Atualiza chaves preservando o restante do arquivo. Retorna backup."""
    bak = backup_file(path)
    lines = open(path, encoding="utf-8", errors="ignore").read().splitlines()
    cur = None; done = set()
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
        elif cur == section and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in updates:
                lines[i] = f"{k}={updates[k]}"; done.add(k)
    # chaves faltantes: insere no fim da secao
    missing = [k for k in updates if k not in done]
    if missing:
        # encontra fim da secao
        idx, insec = len(lines), False
        for i, line in enumerate(lines):
            s = line.strip()
            if s == f"[{section}]":
                insec = True; continue
            if insec and s.startswith("[") and s.endswith("]"):
                idx = i; break
        for k in missing:
            lines.insert(idx, f"{k}={updates[k]}"); idx += 1
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\r\n".join(lines) + "\r\n")
    os.replace(tmp, path)
    return bak

# --------------------------------------------------------- memory scanner ---
try:
    import ctypes
    import ctypes.wintypes as wt
    _kernel32 = ctypes.windll.kernel32
    _PROCESS_VM_READ = 0x0010; _PROCESS_VM_WRITE = 0x0020
    _PROCESS_VM_OPERATION = 0x0008; _PROCESS_QUERY_INFORMATION = 0x0400
    _MEM_COMMIT = 0x1000; _PAGE_GUARD = 0x100
    _WRITABLE = {0x04, 0x40, 0x08}  # READWRITE, EXECUTE_READWRITE, WRITECOPY

    class _MBI(ctypes.Structure):
        _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                    ("AllocationProtect", wt.DWORD), ("__a1", wt.DWORD),
                    ("RegionSize", ctypes.c_size_t), ("State", wt.DWORD),
                    ("Protect", wt.DWORD), ("Type", wt.DWORD)]

    class _PE32(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                    ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                    ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260)]

    def find_process_pid(names):
        # Retorna na ORDEM de preferencia da lista (Shipping antes do launcher stub)
        snap = _kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None, None
        found = {}
        try:
            e = _PE32(); e.dwSize = ctypes.sizeof(_PE32)
            ok = _kernel32.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                if e.szExeFile in names and e.szExeFile not in found:
                    found[e.szExeFile] = e.th32ProcessID
                ok = _kernel32.Process32NextW(snap, ctypes.byref(e))
        finally:
            _kernel32.CloseHandle(snap)
        for nm in names:
            if nm in found:
                return found[nm], nm
        return None, None

    def open_process(pid):
        h = _kernel32.OpenProcess(
            _PROCESS_VM_READ | _PROCESS_VM_WRITE | _PROCESS_VM_OPERATION | _PROCESS_QUERY_INFORMATION,
            False, pid)
        if not h:
            raise OSError(f"OpenProcess falhou ({ctypes.get_last_error()}). Rode como Administrador.")
        return h

    def rpm(handle, addr, size):
        buf = ctypes.create_string_buffer(size)
        read = ctypes.c_size_t(0)
        ok = _kernel32.ReadProcessMemory(
            ctypes.c_void_p(handle), ctypes.c_void_p(addr), buf, size, ctypes.byref(read))
        if not ok or read.value == 0:
            return None
        return buf.raw[:read.value]

    def wpm(handle, addr, data):
        written = ctypes.c_size_t(0)
        _kernel32.WriteProcessMemory(
            ctypes.c_void_p(handle), ctypes.c_void_p(addr), data, len(data), ctypes.byref(written))
        return written.value == len(data)

    def writable_regions(handle):
        mbi = _MBI(); addr = 0; regions = []
        maxaddr = 0x7FFFFFFFFFFF
        while addr < maxaddr:
            r = _kernel32.VirtualQueryEx(ctypes.c_void_p(handle), ctypes.c_void_p(addr),
                                         ctypes.byref(mbi), ctypes.sizeof(mbi))
            if r == 0:
                break
            base = mbi.BaseAddress or 0; size = mbi.RegionSize or 0
            if (mbi.State == _MEM_COMMIT and (mbi.Protect & 0xFF) in _WRITABLE
                    and not (mbi.Protect & _PAGE_GUARD) and size > 0):
                regions.append((base, size))
            nxt = base + size
            if nxt <= addr:
                break
            addr = nxt
        return regions

    def scan_exact(handle, regions, vartype, value, progress=None, cap=300000):
        import numpy as np
        hits = []  # (addr, value)
        total = sum(s for _, s in regions); done = 0
        if vartype == "int":
            target = int(value); dt = np.int32
        else:
            target = np.float32(value); dt = np.float32
        for base, size in regions:
            off = 0
            while off < size:
                chunk = min(4 * 1024 * 1024, size - off)
                raw = rpm(handle, base + off, chunk)
                if raw:
                    n = len(raw) - (len(raw) % 4)
                    arr = np.frombuffer(raw[:n], dtype=dt)
                    idx = np.flatnonzero(arr == target)
                    for i in idx[:max(0, cap - len(hits))]:
                        hits.append((base + off + int(i) * 4,
                                     int(arr[i]) if vartype == "int" else float(arr[i])))
                    if len(hits) >= cap:
                        return hits, True
                off += chunk; done += chunk
                if progress:
                    progress(done, total)
        return hits, False

    def reread_filter(handle, prev, vartype, mode, new_value=None):
        out = []
        for addr, old in prev:
            raw = rpm(handle, addr, 4)
            if not raw or len(raw) < 4:
                continue
            if vartype == "int":
                v = struct.unpack("<i", raw)[0]
            else:
                v = struct.unpack("<f", raw)[0]
            keep = False
            if mode == "increased": keep = v > old
            elif mode == "decreased": keep = v < old
            elif mode == "unchanged": keep = v == old
            elif mode == "changed": keep = v != old
            elif mode == "exact":
                keep = (v == int(new_value)) if vartype == "int" else (v == float(new_value))
            if keep:
                out.append((addr, v))
        return out

    def write_value(handle, addr, vartype, value):
        if vartype == "int":
            return wpm(handle, addr, struct.pack("<i", int(value)))
        return wpm(handle, addr, struct.pack("<f", float(value)))
except Exception as _e:  # scanner indisponivel nao deve derrubar o trainer
    scan_exact = None
    _scanner_error = str(_e)

# ------------------------------------------------------------------- GUI ----
def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False

def relaunch_as_admin():
    if getattr(sys, "frozen", False):
        params = ""
        exe = sys.executable
    else:
        exe = sys.executable
        params = f'"{os.path.abspath(__file__)}"'
    ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)

def launch_game():
    # Tenta Steam URI; fallback para o exe launcher do jogo
    try:
        os.startfile(STEAM_URI)
        return True, "Steam URI enviado"
    except Exception as e:
        for base in GAME_DIR_CANDIDATES:
            exe = os.path.join(base, "PUKEY_GODDESS_SHOT_TRICK.exe")
            if os.path.exists(exe):
                os.startfile(exe)
                return True, f"Launcher iniciado: {exe}"
        return False, f"Nao foi possivel iniciar o jogo: {e}"

def build_gui():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog

    # Instancia unica: se ja houver um trainer aberto, traz ele pra frente e sai
    try:
        _hwnd0 = ctypes.windll.user32.FindWindowW(None, "PUKEY GODDESS SHOT TRICK — Trainer (UE5.8 / Bacchus)")
        if _hwnd0:
            ctypes.windll.user32.ShowWindow(_hwnd0, 9)
            ctypes.windll.user32.SetForegroundWindow(_hwnd0)
            return
    except Exception:
        pass
    try:
        _k32 = ctypes.WinDLL("kernel32", use_errno=True)
        _mutex = _k32.CreateMutexW(None, False, "Local\\PukeyGoddessTrainerSingleInstance")
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            _hwnd = ctypes.windll.user32.FindWindowW(None, "PUKEY GODDESS SHOT TRICK — Trainer (UE5.8 / Bacchus)")
            if _hwnd:
                ctypes.windll.user32.ShowWindow(_hwnd, 9)
                ctypes.windll.user32.SetForegroundWindow(_hwnd)
            return
        globals()["_trainer_mutex"] = _mutex
    except Exception:
        pass

    root = tk.Tk()
    root.title("PUKEY GODDESS SHOT TRICK — Trainer (UE5.8 / Bacchus)")
    _W, _H = 1040, 800
    root.geometry(f"{_W}x{_H}")
    root.minsize(900, 620)
    # Tema escuro roxo/dourado
    root.configure(bg="#0a0a0a")
    for _opt, _val in [("*background", "#161616"), ("*foreground", "#e9ebf5"),
                       ("*activeBackground", "#2e2e2e"), ("*activeForeground", "#ffffff"),
                       ("*selectBackground", "#ff8c1a"), ("*selectForeground", "#000000"),
                       ("*insertBackground", "#ffffff"), ("*disabledForeground", "#7d8499"),
                       ("*selectColor", "#ff8c1a"),
                       ("*highlightBackground", "#0a0a0a"), ("*highlightColor", "#ff8c1a")]:
        try:
            root.option_add(_opt, _val)
        except Exception:
            pass
    try:
        _ico = r"D:\Program Files (x86)\Steam\steam\games\d29eb4dcb6432c3a1ad9795f85d05bacb8646099.ico"
        if os.path.exists(_ico):
            root.iconbitmap(_ico)
    except Exception:
        pass
    try:
        _style = ttk.Style(root)
        _style.theme_use("clam")
        _style.configure("TFrame", background="#0a0a0a")
        _style.configure("TLabel", background="#0a0a0a", foreground="#e9ebf5", font=("Segoe UI", 10))
        _style.configure("TLabelframe", background="#161616", bordercolor="#3a4055")
        _style.configure("TLabelframe.Label", background="#161616", foreground="#ff8c1a",
                         font=("Segoe UI", 10, "bold"))
        _style.configure("TNotebook", background="#0a0a0a", bordercolor="#0a0a0a")
        _style.configure("TNotebook.Tab", background="#262b3a", foreground="#cfd3e0",
                         font=("Segoe UI", 11), padding=(14, 7))
        _style.map("TNotebook.Tab", background=[("selected", "#ff8c1a")], foreground=[("selected", "#000000")])
        _style.configure("TButton", background="#262b3a", foreground="#e9ebf5",
                         font=("Segoe UI", 10), padding=(9, 5), bordercolor="#3a4055")
        _style.map("TButton", background=[("active", "#2e2e2e"), ("pressed", "#ff8c1a")])
        _style.configure("TEntry", fieldbackground="#12151d", foreground="#e9ebf5",
                         insertcolor="#ffffff", bordercolor="#3a4055")
        _style.configure("TCheckbutton", background="#0a0a0a", foreground="#e9ebf5", font=("Segoe UI", 10))
    except Exception:
        pass
    try:
        _sw, _sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{_W}x{_H}+{max(0, (_sw - _W) // 2)}+{max(0, (_sh - _H) // 2)}")
    except Exception:
        pass
    root.lift()
    root.focus_force()
    # Sempre por cima: so some se o usuario minimizar/Fechar nos botoes
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass

    log_box = tk.Text(root, height=6, state="disabled", font=("Consolas", 9))
    def log(msg):
        log_box.configure(state="normal")
        log_box.insert("end", msg + "\n"); log_box.see("end")
        log_box.configure(state="disabled")

    status = tk.StringVar(value="Carregando saves...")
    proc_id_var = tk.StringVar(value="—")
    # Barra do Windows mantida de proposito: botao na taskbar (janela nao "some" mais)

    # Titulo customizado estilo FLiNG (arrastavel, minimizar/fechar laranja)
    _header = tk.Frame(root, bg="#000000", height=42); _header.pack(fill="x", side="top")
    _header.pack_propagate(False)
    tk.Label(_header, text="PUKEY GODDESS SHOT TRICK", bg="#000000", fg="#ff8c1a",
             font=("Segoe UI", 16, "bold")).pack(side="left", expand=True, pady=8)
    tk.Button(_header, text="✕", bg="#000000", fg="#ff8c1a", bd=0, activebackground="#000000",
              activeforeground="#ff8c1a", font=("Segoe UI", 13, "bold"), command=root.destroy).pack(side="right", padx=(2, 8))
    tk.Button(_header, text="—", bg="#000000", fg="#ff8c1a", bd=0, activebackground="#000000",
              activeforeground="#ff8c1a", font=("Segoe UI", 14, "bold"), command=root.iconify).pack(side="right", padx=2)
    _drag = {"x": 0, "y": 0}
    def _drag_start(e):
        _drag["x"], _drag["y"] = e.x, e.y
    def _drag_move(e):
        root.geometry(f"+{e.x_root - _drag['x']}+{e.y_root - _drag['y']}")
    _header.bind("<ButtonPress-1>", _drag_start); _header.bind("<B1-Motion>", _drag_move)

    _body = tk.Frame(root, bg="#0a0a0a"); _body.pack(fill="both", expand=True, side="top")

    _side = tk.Frame(_body, bg="#000000", width=272); _side.pack(side="left", fill="y"); _side.pack_propagate(False)
    try:
        _res = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        _cover_path = os.path.join(_res, "cover.png")
        if os.path.exists(_cover_path):
            _cover_img = tk.PhotoImage(file=_cover_path).subsample(2, 2)
            tk.Label(_side, image=_cover_img, bg="#000000").pack(padx=10, pady=(10, 8), anchor="w")
            _side._cover_ref = _cover_img
    except Exception:
        pass
    _info_font = ("Segoe UI", 9)
    tk.Label(_side, text="Game Process Name:", bg="#000000", fg="#ffffff", font=_info_font, anchor="w").pack(fill="x", padx=12, pady=(4, 0))
    tk.Label(_side, text="PUKEY_GODDESS_SHOT_TRICK-\nWin64-Shipping.exe", bg="#000000", fg="#9a9a9a", font=_info_font, anchor="w", justify="left").pack(fill="x", padx=12)
    tk.Label(_side, text="Process ID:", bg="#000000", fg="#ffffff", font=_info_font, anchor="w").pack(fill="x", padx=12, pady=(6, 0))
    tk.Label(_side, textvariable=proc_id_var, bg="#000000", fg="#9a9a9a", font=_info_font, anchor="w").pack(fill="x", padx=12)
    tk.Label(_side, text="Credit: PukeyTrainer", bg="#000000", fg="#9a9a9a", font=_info_font, anchor="w").pack(fill="x", padx=12, pady=(10, 0))
    tk.Label(_side, text="Trainer Version: Latest", bg="#000000", fg="#9a9a9a", font=_info_font, anchor="w").pack(fill="x", padx=12)
    tk.Label(_side, textvariable=status, bg="#000000", fg="#ff8c1a", font=("Segoe UI", 8), anchor="w", wraplength=250, justify="left").pack(fill="x", padx=12, pady=(10, 0))
    tk.Button(_side, text="▶ Iniciar jogo (Steam)", command=lambda: log(launch_game()[1])).pack(fill="x", padx=12, pady=(14, 2))
    tk.Button(_side, text="Reabrir como Administrador",
              command=lambda: (relaunch_as_admin(), log("Reabrindo como administrador..."))).pack(fill="x", padx=12, pady=2)
    _admin_lbl = "Admin: SIM" if is_admin() else "Admin: NÃO — scanner pode falhar"
    tk.Label(_side, text=_admin_lbl, bg="#000000", fg="#ffb84d" if not is_admin() else "#2ecc71",
             font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x", padx=12, pady=(2, 8))

    _content = tk.Frame(_body, bg="#0a0a0a"); _content.pack(side="left", fill="both", expand=True)
    tab_main = tk.Frame(_content, bg="#0a0a0a")
    tab_save = tk.Frame(_content, bg="#161616")
    tab_cfg = tk.Frame(_content, bg="#161616")
    tab_scan = tk.Frame(_content, bg="#161616")
    tab_help = tk.Frame(_content, bg="#161616")
    _pages = {"trainer": tab_main, "save": tab_save, "cfg": tab_cfg, "scan": tab_scan, "help": tab_help}
    _nav_btns = {}
    def show_page(key):
        for _f in _pages.values():
            _f.pack_forget()
        _pages[key].pack(fill="both", expand=True)
        for _k, _b in _nav_btns.items():
            try:
                _b.configure(fg="#ff8c1a" if _k == key else "#d7d7d7")
            except Exception:
                pass
    _navrow = tk.Frame(_content, bg="#000000")
    for _key, _txt in [("trainer", "Trainer"), ("save", "Save Editor"), ("cfg", "Config do jogo"), ("scan", "Scanner (memória)"), ("help", "Ajuda")]:
        _nb_btn = tk.Button(_navrow, text=_txt, bg="#000000", fg="#d7d7d7", bd=0,
                            activebackground="#000000", activeforeground="#ff8c1a",
                            font=("Segoe UI", 11, "bold"), command=(lambda k=_key: show_page(k)))
        _nb_btn.pack(side="left", padx=(10, 16), pady=6)
        _nav_btns[_key] = _nb_btn
    _navrow.pack(fill="x", side="top")
    show_page("trainer")
    if not os.path.exists(GAMEDATA_PATH):
        tk.Label(tab_save, text=f"GameData.sav nao encontrado em:\n{GAMEDATA_PATH}\nAbra o jogo 1 vez e avance um pouco.",
                 fg="red", justify="left").pack(padx=10, pady=10, anchor="w")
        fields = {}
    else:
        fields = {}
        grid = ttk.Labelframe(tab_save, text="Valores do save (números)")
        grid.pack(fill="x", padx=10, pady=(8, 4))
        model0 = load_model(GAMEDATA_PATH)
        for i, nm in enumerate(INT_FIELDS):
            r, c = divmod(i, 3)
            fr = tk.Frame(grid); fr.grid(row=r, column=c, padx=4, pady=2, sticky="w")
            tk.Label(fr, text=nm).pack(side="left")
            e = tk.Entry(fr, width=14); e.pack(side="left", padx=2)
            try: e.insert(0, str(model0.value(nm)))
            except Exception: e.insert(0, "")
            fields[nm] = e
        row2 = tk.Frame(tab_save); row2.pack(fill="x", padx=10)
        won_var = tk.BooleanVar(value=bool(model0.value_or("bHasWonAgainstFam", False)))
        tk.Checkbutton(row2, text="bHasWonAgainstFam (já venceu a Fam)", variable=won_var).pack(side="left")
        tk.Label(tab_save, text="Listas (separar por vírgula)", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(8, 0))

        def text_field(label, key):
            fr = tk.Frame(tab_save); fr.pack(fill="x", padx=10, pady=2)
            tk.Label(fr, text=label, width=34, anchor="w").pack(side="left")
            e = tk.Entry(fr); e.pack(side="left", fill="x", expand=True)
            try:
                v = model0.value(key)
                if isinstance(v, list):
                    e.insert(0, ", ".join(str(x) for x in v))
                elif isinstance(v, dict):
                    e.insert(0, ", ".join(f"{k}={x}" for k, x in v.get("entries", {}).items()))
            except Exception:
                pass
            return e
        e_endings = text_field("AchievedEndingIDs (ints csv)", "AchievedEndingIDs")
        e_drinks = text_field("UnlockedDrinkIDs (ints csv)", "UnlockedDrinkIDs")
        e_souls = text_field("AcquiredSoulCounts (NOME=n)", "AcquiredSoulCounts")
        e_keys = text_field("OwnedKeyItemIDs (nomes csv)", "OwnedKeyItemIDs")

        summary_var = tk.StringVar()
        _sum = ttk.Labelframe(tab_save, text="Resumo atual do save")
        _sum.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(_sum, textvariable=summary_var, anchor="w", wraplength=1000).pack(fill="x", padx=8, pady=6)
        def refresh_summary(m):
            try:
                _souls = m.value_or('AcquiredSoulCounts', {}) or {}
                summary_var.set(
                    f"Coins {m.value_or('Coins', 0)}  •  Level {m.value_or('PlayerLevel', 0)}  •  XP {m.value_or('TotalXP', 0)}  •  "
                    f"Rodadas limpas: {m.value_or('ClearRoundIndex', 0)}  •  Bebidas: {len(m.value_or('UnlockedDrinkIDs', []))}/12  •  "
                    f"Finais: {m.value_or('AchievedEndingIDs', [])}  •  Souls: {len(_souls.get('entries', {}))}  •  "
                    f"Chaves: {', '.join(m.value_or('OwnedKeyItemIDs', []))}")
            except Exception as ex:
                summary_var.set(f"(resumo indisponível: {ex})")
        refresh_summary(model0)

        def parse_ints(txt):
            return [int(x) for x in txt.replace(";", ",").split(",") if x.strip()]
        def parse_names(txt):
            return [x.strip() for x in txt.replace(";", ",").split(",") if x.strip()]
        def parse_name_int(txt):
            out = {}
            for part in txt.split(","):
                if "=" in part:
                    k, v = part.split("=", 1); out[k.strip()] = int(v)
            return out

        def reload_save():
            for e in fields.values():
                e.delete(0, "end")
            m = load_model(GAMEDATA_PATH)
            for nm, e in fields.items():
                try: e.insert(0, str(m.value(nm)))
                except Exception: pass
            won_var.set(bool(m.value_or("bHasWonAgainstFam", False)))
            for e, k in [(e_endings, "AchievedEndingIDs"), (e_drinks, "UnlockedDrinkIDs")]:
                e.delete(0, "end"); e.insert(0, ", ".join(str(x) for x in m.value_or(k, [])))
            e_souls.delete(0, "end")
            e_souls.insert(0, ", ".join(f"{k}={v}" for k, v in (m.value_or("AcquiredSoulCounts", {}) or {}).get("entries", {}).items()))
            e_keys.delete(0, "end"); e_keys.insert(0, ", ".join(m.value_or("OwnedKeyItemIDs", [])))
            refresh_summary(m)
            log("Save recarregado.")

        def apply_save():
            try:
                with open(GAMEDATA_PATH, "rb") as f:
                    data = f.read()
                for nm, e in fields.items():
                    v = e.get().strip()
                    if v != "": data = GvasModel(data).set_int(nm, int(v))
                _cm = GvasModel(data)
                if "bHasWonAgainstFam" in _cm.by_name:
                    data = _cm.set_bool("bHasWonAgainstFam", won_var.get())
                if e_endings.get().strip():
                    data = GvasModel(data).set_int_array("AchievedEndingIDs", parse_ints(e_endings.get()))
                if e_drinks.get().strip():
                    data = GvasModel(data).set_int_array("UnlockedDrinkIDs", parse_ints(e_drinks.get()))
                if e_souls.get().strip():
                    data = GvasModel(data).set_name_int_map("AcquiredSoulCounts", parse_name_int(e_souls.get()))
                if e_keys.get().strip():
                    data = GvasModel(data).set_name_array("OwnedKeyItemIDs", parse_names(e_keys.get()))
                GvasModel(data)  # valida antes de gravar
                bak = save_bytes(GAMEDATA_PATH, data, make_backup=True)
                log(f"Save aplicado com backup: {bak}")
                reload_save()
                messagebox.showinfo("Trainer", "Save atualizado!\nFeche e reabra o jogo para carregar.")
            except Exception as ex:
                log(f"ERRO ao aplicar: {ex}")
                messagebox.showerror("Trainer", f"Erro ao aplicar save:\n{ex}")

        def restore_backup():
            bak = latest_backup(GAMEDATA_PATH)
            if not bak:
                messagebox.showinfo("Trainer", "Nenhum backup (.bak) encontrado."); return
            if messagebox.askyesno("Trainer", f"Restaurar backup?\n{bak}"):
                cur = backup_file(GAMEDATA_PATH)
                shutil.copy2(bak, GAMEDATA_PATH)
                log(f"Backup restaurado ({bak}); save anterior guardado em {cur}")
                reload_save()

        def backup_zip():
            zip_path = filedialog.asksaveasfilename(defaultextension=".zip", initialfile="PUKEY_backup.zip")
            if not zip_path: return
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
                for p in [GAMEDATA_PATH, SYSTEMDATA_PATH, CONFIG_PATH]:
                    if os.path.exists(p): z.write(p, os.path.basename(p))
            log(f"Backup ZIP criado: {zip_path}")

        row3 = tk.Frame(tab_save); row3.pack(fill="x", padx=10, pady=8)
        tk.Button(row3, text="Recarregar", command=reload_save).pack(side="left", padx=2)
        _apply_btn = tk.Button(row3, text="APLICAR SAVE (com backup)", command=apply_save,
                               bg="#e8e8e8", fg="#000000", activebackground="#ffffff", activeforeground="#000000")
        _apply_btn.pack(side="left", padx=2)
        tk.Button(row3, text="Restaurar backup", command=restore_backup).pack(side="left", padx=2)
        tk.Button(row3, text="Backup ZIP...", command=backup_zip).pack(side="left", padx=2)

        row4 = ttk.Labelframe(tab_save, text="Presets (só preenchem os campos — revise antes de aplicar)")
        row4.pack(fill="x", padx=10, pady=(8, 2))
        def preset_drinks():
            e_drinks.delete(0, "end"); e_drinks.insert(0, ", ".join(map(str, DRINK_IDS_ALL)))
        def preset_endings():
            e_endings.delete(0, "end"); e_endings.insert(0, ", ".join(map(str, ENDING_IDS_PRESET)))
        def preset_souls():
            e_souls.delete(0, "end"); e_souls.insert(0, ", ".join(f"{k}=1" for k in SOUL_NAMES_KNOWN))
        def preset_keys():
            e_keys.delete(0, "end"); e_keys.insert(0, ", ".join(KEY_IDS_PRESET))
        tk.Button(row4, text="Todas as 12 bebidas", command=preset_drinks).pack(side="left", padx=2)
        tk.Button(row4, text="Finais 1-9", command=preset_endings).pack(side="left", padx=2)
        tk.Button(row4, text="11 Souls conhecidas", command=preset_souls).pack(side="left", padx=2)
        tk.Button(row4, text="Chaves SILVER/GOLD/GODDESS", command=preset_keys).pack(side="left", padx=2)
        tk.Label(tab_save, text="Dica: presets apenas preenchem os campos — revise e clique em APLICAR SAVE. "
                                 "Feche o jogo antes de editar o .sav.", fg="#b9bdd1", justify="left", wraplength=1000
                 ).pack(padx=10, pady=4, anchor="w")

    # ---- aba Config ----
    # tab_cfg ja criado na estrutura FLiNG acima
    SEC = "/Script/Bacchus.BCS_GameUserSettings"
    if not os.path.exists(CONFIG_PATH):
        tk.Label(tab_cfg, text=f"GameUserSettings.ini nao encontrado:\n{CONFIG_PATH}", fg="red", justify="left").pack(padx=10, pady=10)
        cfg_fields = {}
    else:
        cfg = read_ini_section(CONFIG_PATH, SEC)
        cfg_fields = {}
        def cfg_row(label, key, hint=""):
            fr = tk.Frame(tab_cfg); fr.pack(fill="x", padx=10, pady=2)
            tk.Label(fr, text=label, width=36, anchor="w").pack(side="left")
            e = tk.Entry(fr, width=22); e.pack(side="left")
            e.insert(0, cfg.get(key, ""))
            if isinstance(hint, str) and hint:
                tk.Label(fr, text=hint, fg="#9aa0b5").pack(side="left", padx=4)
            cfg_fields[key] = e; return e
        eff_var = tk.BooleanVar(value=(cfg.get("bSpecialScreenEffect", "True") == "True"))
        tk.Checkbutton(tab_cfg, text="Efeito especial de tela (beber/embriaguez) — desmarque p/ desligar",
                       variable=eff_var).pack(anchor="w", padx=10, pady=4)
        cfg_row("Velocidade do texto", "TextSpeedType", "(valor bruto do ini)")
        cfg_row("Volume Master %", "SoundVolumeMaster")
        cfg_row("Volume BGM %", "SoundVolumeBGM")
        cfg_row("Volume SE %", "SoundVolumeSE")
        cfg_row("Volume Voz %", "SoundVolumeVoice")
        cfg_row("FOV da busca", "SearchFieldOfView")
        cfg_row("Sensibilidade mouse", "LookSensitivityMouse")
        cfg_row("Limite de FPS", "FrameRateLimit", "(0 = sem limite padrao do jogo)")
        cfg_row("Resolucao X", "ResolutionSizeX")
        cfg_row("Resolucao Y", "ResolutionSizeY")
        cfg_row("FullscreenMode", "PreferredFullscreenMode", "(UE: 0=fullscreen 1=janela 2=sem bordas)")
        def apply_cfg():
            try:
                upd = {k: e.get().strip() for k, e in cfg_fields.items() if e.get().strip() != ""}
                upd["bSpecialScreenEffect"] = "True" if eff_var.get() else "False"
                upd["FullscreenMode"] = upd.get("PreferredFullscreenMode", cfg.get("FullscreenMode", "1"))
                upd["LastConfirmedFullscreenMode"] = upd["FullscreenMode"]
                bak = write_ini_keys(CONFIG_PATH, SEC, upd)
                log(f"Config aplicada (backup: {bak}). Reinicie o jogo.")
                messagebox.showinfo("Trainer", "Config atualizada. Reinicie o jogo.")
            except Exception as ex:
                log(f"ERRO config: {ex}"); messagebox.showerror("Trainer", str(ex))
        tk.Button(tab_cfg, text="Aplicar config (com backup)", command=apply_cfg).pack(padx=10, pady=8, anchor="w")

    # ---- aba Scanner ----
    # tab_scan ja criado na estrutura FLiNG acima
    scan_state = {"handle": None, "pid": None, "results": [], "frozen": {}, "thread": None, "stop": False}
    tk.Label(tab_scan, justify="left", anchor="w", fg="#d0d4e6", wraplength=1000, text=(
        "Variáveis reais do jogo (procure pelo VALOR que você vê no HUD, não pelo nome):\n"
        " • CurrentAlcohol = embriaguez atual do jogador  •  AlcoholMax = máximo dele\n"
        " • FamCurrentAlcohol / FamAlcoholMax = Femme Soule (a demônio)\n"
        " • TotalTP = pontos TP  •  CurrentRound = rodada atual\n"
        "Como funciona: 1) abra o jogo  2) Attach  3) First Scan com o valor do HUD\n"
        "4) mude o valor no jogo (beba, ganhe TP...)  5) Next Increased/Decreased/Unchanged até restar 1 endereço.")).pack(padx=10, pady=6, anchor="w")
    row = tk.Frame(tab_scan); row.pack(fill="x", padx=10)
    type_var = tk.StringVar(value="int")
    tk.Label(row, text="Tipo:").pack(side="left")
    tk.OptionMenu(row, type_var, "int", "float").pack(side="left", padx=2)
    val_var = tk.StringVar()
    tk.Label(row, text="Valor:").pack(side="left", padx=4)
    tk.Entry(row, textvariable=val_var, width=16).pack(side="left")
    attach_lbl = tk.StringVar(value="Processo: nao anexado")
    def do_attach():
        if scan_exact is None:
            log("Scanner indisponivel nesta maquina (numpy/ctypes)."); return
        pid, pname = find_process_pid(GAME_PROCESS_NAMES)
        if not pid:
            attach_lbl.set("Processo: NAO encontrado (abra o PUKEY GODDESS SHOT TRICK primeiro)")
            log("Jogo nao esta rodando. Inicie o jogo e tente Attach de novo."); return
        try:
            h = open_process(pid)
        except Exception as ex:
            attach_lbl.set(f"Processo: erro ({ex})"); log(str(ex)); return
        scan_state["handle"], scan_state["pid"] = h, pid
        attach_lbl.set(f"Processo: {pname} (PID {pid}) anexado")
        log(f"Anexado a {pname} PID={pid}")
    _attach_btn = tk.Button(row, text="Attach", command=do_attach,
                            bg="#ff8c1a", fg="#000000", activebackground="#ffa03d", activeforeground="#000000")
    _attach_btn.pack(side="left", padx=6)
    tk.Label(row, textvariable=attach_lbl).pack(side="left")
    res_list = tk.Listbox(tab_scan, height=12); res_list.pack(fill="both", expand=True, padx=10, pady=6)
    def show_results():
        res_list.delete(0, "end")
        for addr, v in scan_state["results"][:500]:
            res_list.insert("end", f"0x{addr:X}  =  {v}")
        log(f"Resultados: {len(scan_state['results'])} (mostrando ate 500)")
    def do_first():
        if not scan_state["handle"]:
            log("Attach primeiro."); return
        try: val = float(val_var.get()) if type_var.get() == "float" else int(val_var.get())
        except Exception: log("Valor invalido."); return
        def work():
            regions = writable_regions(scan_state["handle"])
            hits, capped = scan_exact(scan_state["handle"], regions, type_var.get(), val)
            scan_state["results"] = hits
            root.after(0, show_results)
            if capped: root.after(0, lambda: log("AVISO: limite de 300k resultados — refine com Next Scan."))
        threading.Thread(target=work, daemon=True).start()
        log("First Scan em andamento (pode levar segundos)...")
    def do_next(mode):
        if not scan_state["handle"] or not scan_state["results"]:
            log("Faca First Scan antes."); return
        nv = val_var.get() if mode == "exact" else None
        scan_state["results"] = reread_filter(scan_state["handle"], scan_state["results"], type_var.get(), mode, nv)
        show_results()
    row2 = tk.Frame(tab_scan); row2.pack(fill="x", padx=10)
    _first_btn = tk.Button(row2, text="First Scan", command=do_first,
                           bg="#ff8c1a", fg="#0a0a0a", activebackground="#f3c96b", activeforeground="#0a0a0a")
    _first_btn.pack(side="left", padx=2)
    tk.Button(row2, text="Next: Increased", command=lambda: do_next("increased")).pack(side="left", padx=2)
    tk.Button(row2, text="Next: Decreased", command=lambda: do_next("decreased")).pack(side="left", padx=2)
    tk.Button(row2, text="Next: Unchanged", command=lambda: do_next("unchanged")).pack(side="left", padx=2)
    tk.Button(row2, text="Next: Exato (usa Valor)", command=lambda: do_next("exact")).pack(side="left", padx=2)
    rowp = tk.Frame(tab_scan); rowp.pack(fill="x", padx=10, pady=2)
    tk.Label(rowp, text="Guias ao vivo:").pack(side="left")
    def guide(var_name, hud_hint, after_hint, freeze_hint):
        type_var.set("int")
        log(f"[GUIA {var_name}] {hud_hint} Digite esse numero em Valor -> First Scan. "
            f"{after_hint} Repita Next ate restar 1 -> 'Congelar unico resultado' com: {freeze_hint}")
    tk.Button(rowp, text="Alcohol do jogador", command=lambda: guide(
        "CurrentAlcohol", "Veja a embriaguez ATUAL do jogador no HUD e digite em Valor.",
        "Beba no jogo (valor sobe) -> Next Increased; se usar item que baixa, Next Decreased.",
        "0 (sempre sobrio) ou valor que voce quer fixar")).pack(side="left", padx=2)
    tk.Button(rowp, text="AlcoholMax", command=lambda: guide(
        "AlcoholMax", "Veja o AlcoholMax (maximo) no HUD/personagem e digite em Valor.",
        "Mude de nivel/round ou use bonus que altera o max -> Next Increased/Decreased.",
        "999 (maximo alto)")).pack(side="left", padx=2)
    tk.Button(rowp, text="Alcohol da Femme Soule", command=lambda: guide(
        "FamCurrentAlcohol", "Veja a embriaguez ATUAL da Femme Soule/Fam no HUD.",
        "Faca ela beber no jogo -> Next Increased.",
        "0 (ela nunca embriaga) ou 100 (vitoria rapida, teste)")).pack(side="left", padx=2)
    tk.Button(rowp, text="TP total", command=lambda: guide(
        "TotalTP", "Veja seu TP total atual em Valor.",
        "Ganhe/gaste TP no jogo -> Next Increased/Decreased.",
        "9999")).pack(side="left", padx=2)
    tk.Button(rowp, text="Rodada atual", command=lambda: guide(
        "CurrentRound", "Veja o numero da rodada atual em Valor.",
        "Avance uma rodada -> Next Increased.",
        "99 (cuidado: pode pular fases) ou o numero desejado")).pack(side="left", padx=2)
    frz_name = tk.StringVar(); frz_val = tk.StringVar(); frz_list = tk.Listbox(tab_scan, height=5)
    def freeze_loop():
        while not scan_state["stop"]:
            if scan_state["handle"]:
                for addr, (vt, val) in list(scan_state["frozen"].items()):
                    try: write_value(scan_state["handle"], addr, vt, val)
                    except Exception: pass
            time.sleep(0.15)
    scan_state["thread"] = threading.Thread(target=freeze_loop, daemon=True); scan_state["thread"].start()
    def add_freeze():
        sel = res_list.curselection()
        if not sel: log("Selecione um endereco na lista."); return
        addr, _v = scan_state["results"][sel[0]]
        nm = frz_name.get().strip() or f"0x{addr:X}"
        try: val = float(frz_val.get()) if type_var.get() == "float" else int(frz_val.get())
        except Exception: log("Valor de freeze invalido."); return
        scan_state["frozen"][addr] = (type_var.get(), val)
        frz_list.insert("end", f"{nm} @ 0x{addr:X} = {val} ({type_var.get()})")
        log(f"Freeze: {nm} @ 0x{addr:X} = {val}")
    def freeze_unique():
        if len(scan_state["results"]) != 1:
            log(f"Congelar unico: ha {len(scan_state['results'])} resultados (precisa exatamente 1). "
                "Continue com Next ate restar 1.")
            return
        addr, _v = scan_state["results"][0]
        try:
            val = float(frz_val.get()) if type_var.get() == "float" else int(frz_val.get())
        except Exception:
            log("Preencha 'Congelar em:' com um numero antes (ex.: 0, 999, 9999)."); return
        nm = frz_name.get().strip() or f"0x{addr:X}"
        scan_state["frozen"][addr] = (type_var.get(), val)
        frz_list.insert("end", f"{nm} @ 0x{addr:X} = {val} ({type_var.get()})")
        log(f"Freeze unico: {nm} @ 0x{addr:X} = {val}")
    def remove_freeze():
        sel = frz_list.curselection()
        if not sel: return
        frz_list.delete(sel[0])
        rescan = list(scan_state["frozen"].keys())
        if sel[0] < len(rescan):
            del scan_state["frozen"][rescan[sel[0]]]
    row3 = tk.Frame(tab_scan); row3.pack(fill="x", padx=10, pady=4)
    tk.Label(row3, text="Nome:").pack(side="left"); tk.Entry(row3, textvariable=frz_name, width=16).pack(side="left", padx=2)
    tk.Label(row3, text="Congelar em:").pack(side="left"); tk.Entry(row3, textvariable=frz_val, width=14).pack(side="left", padx=2)
    tk.Button(row3, text="Adicionar freeze", command=add_freeze).pack(side="left", padx=4)
    tk.Button(row3, text="Congelar unico resultado", command=freeze_unique).pack(side="left", padx=2)
    tk.Button(row3, text="Remover freeze", command=remove_freeze).pack(side="left", padx=2)
    frz_list.pack(fill="x", padx=10)

    # ---- aba Ajuda ----
    # tab_help ja criado na estrutura FLiNG acima
    tk.Label(tab_help, justify="left", anchor="w", wraplength=1000, text=(
        "INSTALACAO\n"
        " • Este trainer e OFFLINE: nao baixa nada da internet (o erro 403 era do instalador antigo).\n"
        " • Rode como Administrador para o scanner de memoria anexar no jogo.\n\n"
        "USO RAPIDO\n"
        " 1) Feche o jogo antes de editar o .sav (o jogo sobrescreve o save ao sair).\n"
        " 2) Aba Save Editor: ajuste Coins/Level/XP/AlcoholMax, presets de bebidas/finais/souls/chaves\n"
        "    -> APLICAR SAVE (cria .bak automatico; Restaurar backup volta atras).\n"
        " 3) Aba Config: efeitos de tela, volumes, FPS, resolucao -> Aplicar (reinicie o jogo).\n"
        " 4) Aba Scanner: com o jogo aberto, Attach -> First Scan pelo valor do HUD -> Next ...\n"
        "    -> selecione o endereco -> Add freeze (ex.: CurrentAlcohol congelado em 0).\n\n"
        "ONTDE FICA O SAVE\n"
        f" {GAMEDATA_PATH}\n {SYSTEMDATA_PATH}\n\n"
        "NOTAS\n"
        " • Enderecos de memoria mudam a cada execucao (objetos UE/GC): por isso nao ha offset fixo.\n"
        " • AchievedEndingIDs/preset 1-9 e editavel no campo: comece pelos IDs que voce ja alcancou.\n"
        " • Backup ZIP na aba Save guarda .sav + ini juntos."
    )).pack(padx=10, pady=8, anchor="nw")

    # ---- pagina principal estilo FLiNG: hotkeys + toggles ----
    _grid = tk.Frame(tab_main, bg="#0a0a0a"); _grid.pack(fill="x", padx=18, pady=(14, 4), anchor="nw")
    tk.Label(_grid, text="", bg="#0a0a0a").grid(row=0, column=0)
    tk.Label(_grid, text="Hotkeys", bg="#0a0a0a", fg="white", font=("Segoe UI", 15, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 10))
    tk.Label(_grid, text="Options", bg="#0a0a0a", fg="white", font=("Segoe UI", 15, "bold")).grid(row=0, column=2, sticky="w", padx=(6, 0), pady=(0, 10))

    def _save_apply(fn, desc):
        try:
            _raw = open(GAMEDATA_PATH, "rb").read()
            _new = fn(_raw)
            GvasModel(_new)
            _bak = save_bytes(GAMEDATA_PATH, _new)
            log(f"[FLiNG] {desc} aplicado no save (backup {_bak}). Se o jogo estiver aberto, feche antes de editar o save.")
            try:
                reload_save()
            except Exception:
                pass
        except Exception as ex:
            log(f"[FLiNG] {desc} erro: {ex}")

    def _guide(topic, varname, hud, change, freeze):
        def _fn(on):
            if on:
                try:
                    type_var.set("int")
                except Exception:
                    pass
                log(f"[FLiNG] {topic}: abra a aba Scanner (memoria) no topo quando for caçar -> variavel: {varname}. "
                    f"{hud} -> First Scan; {change}; repita Next ate restar 1 -> Congelar unico em {freeze}.")
        return _fn

    # ---- caca automatica: anexa, escaneia, filtra e congela sozinho ----
    AUTO_CFG = {
        "soul":     {"name": "Soul", "type": "int", "default": 0, "dir": "changed", "freeze": 9999,
                     "action": "ganhe ou gaste Soul 1 vez"},
        "your_alc": {"name": "Freeze Your Intoxication", "type": "int", "default": 0, "dir": "increased", "freeze": 0,
                     "action": "beba 1 drink"},
        "reveal":   {"name": "Reveal All Drink Proofs", "type": "int", "default": 0, "dir": "changed", "freeze": None,
                     "action": "prepare/revele outro drink"},
        "tricks":   {"name": "Unlimited Drunken Tricks", "type": "int", "default": 0, "dir": "decreased", "freeze": 999,
                     "action": "use 1 Trick"},
        "cooldown": {"name": "No Trick Cooldown", "type": "int", "default": 0, "dir": "decreased", "freeze": 0,
                     "action": "use 1 Trick e observe o cooldown"},
        "roulette": {"name": "Rig the Roulette", "type": "int", "default": 0, "dir": "changed", "freeze": None,
                     "action": "jogue a roleta 1 vez"},
        "speed":    {"name": "Set Game Speed", "type": "float", "default": 1.0, "dir": "increased", "freeze": None,
                     "action": "aperte de novo apos alguns segundos"},
        "draws":    {"name": "Infinite Card Draws", "type": "int", "default": 0, "dir": "decreased", "freeze": 999,
                     "action": "compre 1 carta"},
        "femme":    {"name": "Max Femme Intoxication", "type": "int", "default": 0, "dir": "increased", "freeze": 999,
                     "action": "faca a Femme Soule beber 1 vez"},
        "luck":     {"name": "Luck Multiplier", "type": "float", "default": 1.0, "dir": "changed", "freeze": None,
                     "action": "faca uma acao de sorte/roleta 1 vez"},
    }
    auto_state = {}
    def _auto_off(key):
        st = auto_state.get(key, {})
        addr = st.get("addr")
        if addr is not None and addr in scan_state["frozen"]:
            del scan_state["frozen"][addr]
            log(f"[AUTO] {AUTO_CFG[key]['name']}: freeze removido (0x{addr:X}).")
        auto_state[key] = {"results": [], "stage": 0, "addr": None}
    def _auto_freeze(key, addr, cur_val):
        cfg = AUTO_CFG[key]
        target = cfg["freeze"] if cfg["freeze"] is not None else cur_val
        if key == "speed":
            target = float(_gs_holder["vals"][_gs_holder["idx"]].strip("<> "))
        if key == "luck":
            target = float(_luck_holder["vals"][_luck_holder["idx"]].strip("<> "))
        scan_state["frozen"][addr] = (cfg["type"], target)
        auto_state[key] = {"results": [(addr, cur_val)], "stage": 2, "addr": addr}
        try:
            frz_list.insert("end", f"[AUTO] {cfg['name']} @ 0x{addr:X} = {target}")
        except Exception:
            pass
        log(f"[AUTO] {cfg['name']}: endereco unico achado e congelado @ 0x{addr:X} = {target}. Pronto!")
    def _auto_watch(key):
        # Vigia em segundo plano: filtra sozinho enquanto o jogador faz a acao no jogo
        _cfg = AUTO_CFG[key]
        def _work():
            _n = 0
            while True:
                time.sleep(1.5)
                _st = auto_state.get(key, {})
                if _st.get("stage") != 1:
                    return
                _prev = _st.get("results", [])
                if not _prev:
                    return
                if len(_prev) == 1:
                    root.after(0, lambda a=_prev[0]: _auto_freeze(key, a[0], a[1]))
                    return
                _new = reread_filter(scan_state["handle"], _prev, _cfg["type"], _cfg["dir"])
                if auto_state.get(key, {}).get("stage") != 1:
                    return
                auto_state[key]["results"] = _new
                _n += 1
                def _done(_nn=len(_new), _it=_n):
                    if _nn == 1:
                        _a = auto_state[key]["results"][0]
                        _auto_freeze(key, _a[0], _a[1])
                    elif _nn == 0:
                        auto_state[key] = {"results": [], "stage": 0, "addr": None}
                        log(f"[AUTO] {_cfg['name']}: nada restou — caça reiniciada, ligue o toggle de novo apos fazer: {_cfg['action']}.")
                    elif _it <= 2 or _it % 4 == 0:
                        log(f"[AUTO] {_cfg['name']}: {_nn} candidatos... ({_cfg['action']})")
                root.after(0, _done)
                if len(_new) <= 1:
                    return
        threading.Thread(target=_work, daemon=True).start()
    def _auto_watch_auto(key):
        # Vigia automatica: monitora candidatos; a variavel real muda so na acao do
        # jogador (bebeu/usou) e fica parada entre acoes. Timers mudam toda hora e sao
        # descartados pela frequencia de mudanca. Congela sozinho quando ficar unico.
        _cfg = AUTO_CFG[key]
        def _work():
            _st0 = auto_state.get(key, {})
            _cands = {a: {"orig": v, "last": v, "changes": 0} for a, v in _st0.get("results", [])}
            if not _cands:
                return
            _loops = 0
            while True:
                time.sleep(3.0)
                if auto_state.get(key, {}).get("stage") != 1:
                    return
                _loops += 1
                _pages = {}
                for _a in _cands:
                    _pages.setdefault(_a // 4096, []).append(_a)
                for _pg, _addrs in _pages.items():
                    _raw = rpm(scan_state["handle"], _pg * 4096, 4096)
                    if not _raw:
                        continue
                    for _a in _addrs:
                        _o = _a % 4096
                        if _o + 4 > len(_raw):
                            continue
                        _v = struct.unpack_from("<i" if _cfg["type"] == "int" else "<f", _raw, _o)[0]
                        _e = _cands[_a]
                        if _v != _e["last"]:
                            _e["changes"] += 1; _e["last"] = _v
                _active = []
                for _a, _e in list(_cands.items()):
                    if _cfg["dir"] == "increased":
                        _cond = _e["last"] > _e["orig"]
                    elif _cfg["dir"] == "decreased":
                        _cond = _e["last"] < _e["orig"]
                    else:
                        _cond = _e["last"] != _e["orig"]
                    _ratio = _e["changes"] / _loops if _loops else 0
                    if _e["changes"] >= 1 and _cond and (_loops < 8 or _ratio <= 0.6):
                        _active.append(_a)
                    if _loops >= 8 and _e["changes"] >= 6 and _ratio > 0.6:
                        del _cands[_a]
                    if _loops >= 60 and _e["changes"] == 0 and _active:
                        del _cands[_a]
                if auto_state.get(key, {}).get("stage") != 1:
                    return
                auto_state[key]["results"] = [(a, _cands[a]["last"]) for a in _active if a in _cands]
                if len(_active) == 1:
                    _a = _active[0]
                    root.after(0, lambda a=_a, v=_cands[a]["last"]: _auto_freeze(key, a, v))
                    return
                if _loops <= 2 or _loops % 10 == 0:
                    _n = len(_active)
                    root.after(0, lambda n=_n: log(f"[AUTO] {_cfg['name']}: {n} ativos (de {len(_cands)} monitorados)... ({_cfg['action']})"))
                if _loops > 180:
                    auto_state[key] = {"results": [], "stage": 0, "addr": None}
                    root.after(0, lambda: log(f"[AUTO] {_cfg['name']}: tempo esgotado sem endereco unico — desligue e ligue de novo com o valor do HUD no campo Valor."))
                    return
        threading.Thread(target=_work, daemon=True).start()
    def _auto_step(key):
        cfg = AUTO_CFG[key]
        if scan_exact is None:
            log("[AUTO] Scanner indisponivel (numpy/ctypes)."); return
        if scan_state["handle"] is None:
            do_attach()
        if scan_state["handle"] is None:
            log(f"[AUTO] {cfg['name']}: abra o jogo primeiro (processo nao encontrado)."); return
        st = auto_state.setdefault(key, {"results": [], "stage": 0, "addr": None})
        if st["stage"] == 2:
            log(f"[AUTO] {cfg['name']}: ja congelado @ 0x{st['addr']:X}. Desligue o toggle para remover."); return
        # Uma caça por vez: várias vigias juntas pesam na CPU e travam a janela
        for _k, _st in auto_state.items():
            if _k != key and _st.get("stage") == 1:
                log(f"[AUTO] {cfg['name']}: aguarde a caça de {AUTO_CFG[_k]['name']} terminar (desligue ela para trocar).")
                return
        if st["stage"] == 0:
            val = cfg["default"]
            try:
                _raw = val_var.get().strip()
                if _raw:
                    val = float(_raw) if cfg["type"] == "float" else int(float(_raw))
                if type_var.get() != cfg["type"]:
                    type_var.set(cfg["type"])
            except Exception:
                pass
            log(f"[AUTO] {cfg['name']}: escaneando {cfg['type']}={val}... depois {cfg['action']} a vigia automatica filtra sozinha enquanto voce joga.")
            def _work0(find_key=key, find_val=val, find_cfg=cfg):
                _regions = writable_regions(scan_state["handle"])
                _hits, _capped = scan_exact(scan_state["handle"], _regions, find_cfg["type"], find_val, cap=20000)
                auto_state[find_key]["results"] = _hits
                auto_state[find_key]["stage"] = 1
                def _done():
                    log(f"[AUTO] {find_cfg['name']}: {len(_hits)} candidatos. {find_cfg['action'].capitalize()} — a vigia filtra e congela sozinha.")
                    _auto_watch_auto(find_key)
                root.after(0, _done)
            threading.Thread(target=_work0, daemon=True).start()
            return
        _prev = st["results"]
        if len(_prev) == 1:
            _auto_freeze(key, _prev[0][0], _prev[0][1]); return
        log(f"[AUTO] {cfg['name']}: filtrando {len(_prev)} candidatos ({cfg['dir']})...")
        def _work1(find_key=key, find_prev=list(_prev), find_cfg=cfg):
            _new = reread_filter(scan_state["handle"], find_prev, find_cfg["type"], find_cfg["dir"])
            auto_state[find_key]["results"] = _new
            def _done():
                if len(_new) == 1:
                    _auto_freeze(find_key, _new[0][0], _new[0][1])
                elif len(_new) == 0:
                    auto_state[find_key] = {"results": [], "stage": 0, "addr": None}
                    log(f"[AUTO] {find_cfg['name']}: nada restou — recomecando do zero na proxima apertada.")
                else:
                    log(f"[AUTO] {find_cfg['name']}: restaram {len(_new)}. {find_cfg['action'].capitalize()} a vigia automatica filtra sozinha enquanto voce joga de novo.")
            root.after(0, _done)
        threading.Thread(target=_work1, daemon=True).start()
    def _auto_toggle(key):
        def _fn(on):
            if on:
                _auto_step(key)
            else:
                _auto_off(key)
        return _fn

    def _auto_advance_all():
        _any = False
        for _k, _st in list(auto_state.items()):
            if _st.get("stage") == 1:
                _any = True
                _auto_step(_k)
        if not _any:
            log("[AUTO] Nenhuma caca ativa: ligue um toggle primeiro, faca a acao no jogo e entao aperte Filtrar.")

    def _instant_round(on):
        if not on:
            return
        def _f(b):
            m = GvasModel(b); ci = m.value("ClearRoundIndex")
            d2 = m.set_int("ClearRoundIndex", ci + 1)
            m2 = GvasModel(d2); ent = dict(m2.value("EachRoundWinCounts").get("entries", {}))
            ent[ci] = ent.get(ci, 0) + 1
            d3 = m2.set_int_int_map("EachRoundWinCounts", ent)
            m3 = GvasModel(d3)
            return m3.set_int("LevelWinCount", m3.value("LevelWinCount") + 1)
        _save_apply(_f, "Instant Round Win (ClearRoundIndex+1)")

    def _unlock_cards(on):
        if not on:
            return
        _ids = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 101, 102, 103, 104, 201, 202, 203, 204]
        def _f(b):
            _r = {i: 1 for i in _ids}
            _d = GvasModel(b).set_int_int_map("SkillItemRanks", _r)
            return GvasModel(_d).set_int_int_map("SeenSkillRanks", _r)
        _save_apply(_f, "Unlock All Cards (18 IDs dos assets)")

    def _spill(on):
        _save_apply(lambda b: GvasModel(b).set_bool("bHasWonAgainstFam", bool(on)),
                    f"Instant Make Her Spill (bHasWonAgainstFam={bool(on)})")

    _gs_holder = {"var": None, "idx": 2, "vals": ["< 1.5 >", "< 2.0 >", "< 2.5 >"]}
    def _game_speed(on):
        if on:
            _gs_holder["idx"] = (_gs_holder["idx"] + 1) % len(_gs_holder["vals"])
            _v = _gs_holder["vals"][_gs_holder["idx"]]
            if _gs_holder["var"] is not None:
                _gs_holder["var"].set(_v)
            _auto_step("speed")
        else:
            _auto_off("speed")

    _luck_holder = {"var": None, "idx": 1, "vals": ["< 1.5 >", "< 2.0 >", "< 3.0 >"]}
    def _luck(on):
        if on:
            _luck_holder["idx"] = (_luck_holder["idx"] + 1) % len(_luck_holder["vals"])
            _v = _luck_holder["vals"][_luck_holder["idx"]]
            if _luck_holder["var"] is not None:
                _luck_holder["var"].set(_v)
            _auto_step("luck")
        else:
            _auto_off("luck")

    _hk_bindings = []
    _row = [1]
    def _make_switch(parent, command, row=0):
        _st = {"on": False}
        _cv = tk.Canvas(parent, width=40, height=22, bg="#0a0a0a", highlightthickness=0)
        _cv.grid(row=row, column=1, sticky="w", padx=(0, 14))
        def _draw():
            _cv.delete("all")
            _cv.create_oval(3, 5, 37, 17, fill="#ff8c1a" if _st["on"] else "#3a3a3a", outline="")
            _x = 29 if _st["on"] else 11
            _cv.create_oval(_x - 7, 4, _x + 7, 18, fill="white", outline="")
        def _toggle():
            _st["on"] = not _st["on"]; _draw()
            if command:
                command(_st["on"])
        _cv.bind("<Button-1>", lambda e: _toggle())
        _draw()
        return _toggle

    def _add_row(hotkey, name, kind, command, badge=False, value_text="", numpad=0):
        r = _row[0]; _row[0] += 1
        tk.Label(_grid, text=hotkey, bg="#0a0a0a", fg="white", font=("Segoe UI", 11, "bold")).grid(row=r, column=0, sticky="w", padx=(0, 18), pady=4)
        _val_var = tk.StringVar(value=value_text)
        _mod = 0x11 if hotkey.startswith("Ctrl") else 0x12
        if kind == "apply":
            tk.Button(_grid, text="APPLY", bg="#e8e8e8", fg="#000000", font=("Segoe UI", 8, "bold"),
                      activebackground="#ffffff", command=lambda c=command: c(True)).grid(row=r, column=1, sticky="w", padx=(0, 14))
            _hk_bindings.append((hotkey, 0x60 + numpad, _mod, (lambda c=command: c(True))))
        else:
            _tog = _make_switch(_grid, command, r)
            _hk_bindings.append((hotkey, 0x60 + numpad, _mod, _tog))
        tk.Label(_grid, text=name, bg="#0a0a0a", fg="white", font=("Segoe UI", 11, "bold")).grid(row=r, column=2, sticky="w")
        if value_text:
            tk.Label(_grid, textvariable=_val_var, bg="#0a0a0a", fg="#ff8c1a", font=("Segoe UI", 11, "bold")).grid(row=r, column=3, sticky="w", padx=(8, 0))
        if badge:
            tk.Label(_grid, text="!", bg="#3a3a3a", fg="white", font=("Segoe UI", 9, "bold"), width=2).grid(row=r, column=4, sticky="w", padx=(8, 0))
        return _val_var

    _add_row("Ctrl+Num 1", "No Soul Loss (Infinite Soul)", "toggle", _auto_toggle("soul"), badge=True, numpad=1)
    _add_row("Ctrl+Num 2", "Freeze Your Intoxication", "toggle", _auto_toggle("your_alc"), badge=True, numpad=2)
    _add_row("Ctrl+Num 3", "Reveal All Drink Proofs", "toggle", _auto_toggle("reveal"), numpad=3)
    _add_row("Ctrl+Num 4", "Unlimited Drunken Tricks", "toggle", _auto_toggle("tricks"), numpad=4)
    _add_row("Ctrl+Num 5", "No Trick Cooldown", "toggle", _auto_toggle("cooldown"), numpad=5)
    _add_row("Ctrl+Num 6", "Instant Round Win", "toggle", _instant_round, numpad=6)
    _add_row("Ctrl+Num 7", "Rig the Roulette (Safe Pick)", "toggle", _auto_toggle("roulette"), badge=True, numpad=7)
    _gs_holder["var"] = _add_row("Ctrl+Num 8", "Set Game Speed", "toggle", _game_speed, value_text="< 2.5 >", numpad=8)
    _row[0] += 1
    _add_row("Alt+Num 1", "Edit Money", "apply",
             lambda on: _save_apply(lambda b: GvasModel(b).set_int("Coins", 999999), "Edit Money 999999"),
             badge=True, value_text="999999", numpad=1)
    _add_row("Alt+Num 2", "Edit Soul", "apply", lambda on: _auto_step("soul"),
             badge=True, value_text="9999", numpad=2)
    _add_row("Alt+Num 3", "Infinite Card Draws", "toggle", _auto_toggle("draws"), numpad=3)
    _add_row("Alt+Num 4", "Unlock All Cards", "toggle", _unlock_cards, badge=True, numpad=4)
    _add_row("Alt+Num 5", "Unlock All Endings", "toggle",
             lambda on: _save_apply(lambda b: GvasModel(b).set_int_array("AchievedEndingIDs", ENDING_IDS_PRESET), "Unlock All Endings (1-9)") if on else None, numpad=5)
    _add_row("Alt+Num 6", "Max Femme Intoxication", "toggle", _auto_toggle("femme"), numpad=6)
    _add_row("Alt+Num 7", "Instant Make Her Spill", "toggle", _spill, numpad=7)
    _luck_holder["var"] = _add_row("Alt+Num 8", "Luck Multiplier", "toggle", _luck, value_text="< 2.0 >", numpad=8)

    _valrow = tk.Frame(tab_main, bg="#0a0a0a"); _valrow.pack(side="bottom", pady=(2, 0))
    tk.Label(_valrow, text="Valor atual no jogo (HUD):", bg="#0a0a0a", fg="#d7d7d7", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(16, 6))
    tk.Entry(_valrow, textvariable=val_var, width=12).pack(side="left")
    tk.Label(_valrow, text="(opcional: ajuda a caça automática a começar do valor certo)", bg="#0a0a0a", fg="#9a9a9a", font=("Segoe UI", 9)).pack(side="left", padx=6)
    tk.Button(_valrow, text="Filtrar após ação no jogo", bg="#ff8c1a", fg="#000000", font=("Segoe UI", 10, "bold"),
              activebackground="#ffa03d", command=_auto_advance_all).pack(side="left", padx=10)
    tk.Label(tab_main, text="General Notes: Ctrl+Shift+Home = hotkeys on/off  •  ! = caça automática no Scanner (jogo aberto)",
             bg="#0a0a0a", fg="#9a9a9a", font=("Segoe UI", 9)).pack(side="bottom", pady=10)

    _hk = {"enabled": True, "prev_home": False, "prev": {}}
    _hk_queue = []
    def _hotkey_poll():
        try:
            _gas = ctypes.windll.user32.GetAsyncKeyState
            def _down(vk):
                return bool(_gas(vk) & 0x8000)
            while True:
                try:
                    if _down(0x11) and _down(0x10) and _down(0x24):
                        if not _hk["prev_home"]:
                            _hk["enabled"] = not _hk["enabled"]
                            _hk_queue.append(("log", f"Hotkeys {'ATIVADAS' if _hk['enabled'] else 'DESATIVADAS'} (Ctrl+Shift+Home)"))
                        _hk["prev_home"] = True
                    else:
                        _hk["prev_home"] = False
                    if _hk["enabled"]:
                        for _name, _vk, _mod, _fn in _hk_bindings:
                            _d = _down(_vk) and _down(_mod)
                            if _d and not _hk["prev"].get(_name, False):
                                _hk_queue.append(("call", _fn))
                            _hk["prev"][_name] = _d
                except Exception:
                    pass
                time.sleep(0.05)
        except Exception:
            pass
    def _hk_drain():
        while _hk_queue:
            _kind, _payload = _hk_queue.pop(0)
            if _kind == "log":
                log(_payload)
            else:
                try:
                    _payload()
                except Exception as ex:
                    log(f"Hotkey erro: {ex}")
        try:
            root.after(80, _hk_drain)
        except Exception:
            pass
    threading.Thread(target=_hotkey_poll, daemon=True).start()
    _hk_drain()

    def _update_pid():
        try:
            _pid = find_process_pid(GAME_PROCESS_NAMES)[0] if scan_exact is not None else None
            proc_id_var.set(str(_pid) if _pid else "—")
        except Exception:
            pass
        try:
            root.after(2000, _update_pid)
        except Exception:
            pass
    _update_pid()

    log_box.pack(fill="x", padx=8, pady=(0, 8))
    # status inicial
    found = []
    if os.path.exists(GAMEDATA_PATH): found.append("GameData.sav OK")
    if os.path.exists(SYSTEMDATA_PATH): found.append("SystemData.sav OK")
    if os.path.exists(CONFIG_PATH): found.append("GameUserSettings.ini OK")
    status.set(" | ".join(found) if found else "Saves nao encontrados ainda (abra o jogo 1 vez).")
    log("Trainer pronto. Feche o jogo antes de editar o save.")
    root.mainloop()

# ------------------------------------------------------------------ CLI -----
def cli_dump():
    for path in [GAMEDATA_PATH, SYSTEMDATA_PATH]:
        if os.path.exists(path):
            m = load_model(path)
            print(f"== {path} [{m.cls}]")
            print(json.dumps(m.dump_dict(), ensure_ascii=False, indent=2, default=str))
        else:
            print(f"== {path} (nao encontrado)")

def main(argv):
    if "--selftest" in argv:
        return 0 if selftest() else 1
    if "--dump-save" in argv:
        cli_dump()
        return 0
    if "--set-int" in argv:
        i = argv.index("--set-int"); spec = argv[i + 1]
        name, val = spec.split("=", 1)
        m = load_model(GAMEDATA_PATH)
        data = m.set_int(name, int(val))
        GvasModel(data)
        bak = save_bytes(GAMEDATA_PATH, data)
        print(f"OK {name}={val} (backup {bak})")
        return 0
    if "--launch-game" in argv:
        ok, msg = launch_game(); print(msg); return 0 if ok else 1
    build_gui()
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
