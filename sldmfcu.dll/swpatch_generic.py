import sys, struct
src = sys.argv[1]; dst = sys.argv[2]
FUNC = int(sys.argv[3], 16)
d = bytearray(open(src, 'rb').read())
e = struct.unpack_from('<I', d, 0x3C)[0]
numsec = struct.unpack_from('<H', d, e+6)[0]
optsize = struct.unpack_from('<H', d, e+20)[0]
opt = e+24
magic = struct.unpack_from('<H', d, opt)[0]
imagebase = struct.unpack_from('<Q', d, opt+24)[0] if magic == 0x20b else struct.unpack_from('<I', d, opt+28)[0]
sec_align = struct.unpack_from('<I', d, opt+32)[0]
file_align = struct.unpack_from('<I', d, opt+36)[0]
size_of_image = struct.unpack_from('<I', d, opt+56)[0]
sec_off = opt+optsize
secs = []
for i in range(numsec):
    o = sec_off+i*40
    nm = d[o:o+8].rstrip(b'\0').decode('latin1')
    vs, vaddr, rs, rp = struct.unpack_from('<IIII', d, o+8)
    secs.append(dict(name=nm, vs=vs, va=vaddr, rs=rs, rp=rp, hdr=o))
def align(x, a): return (x + a - 1)//a*a
def rva2off(rva):
    for s in secs:
        if s['va'] <= rva < s['va']+max(s['vs'], s['rs']): return s['rp']+(rva-s['va'])
    return None
print(f"imagebase={imagebase:#x} sec_align={sec_align:#x} file_align={file_align:#x} numsec={numsec}")

# absolute refs to FUNC?
absref = d.count(FUNC.to_bytes(8,'little')) + d.count(FUNC.to_bytes(4,'little'))
print("absolute refs to FUNC:", absref)

# find call sites (e8 rel32 -> FUNC) in file-backed exec sections
sites = []
for s in secs:
    if not (s['rp'] and s['rs']): continue
    if not (struct.unpack_from('<I', d, s['hdr']+36)[0] & 0x20000000): continue
    base_rva = s['va']; body = d[s['rp']:s['rp']+s['rs']]
    i = 0
    while i < len(body)-5:
        if body[i] == 0xe8:
            tgt = imagebase+base_rva+i+5+struct.unpack_from('<i', body, i+1)[0]
            if tgt == FUNC: sites.append(imagebase+base_rva+i)
        i += 1
print("call sites:", [hex(x) for x in sites])
assert sites, "no call sites found"

new_rva = align(max(s['va']+s['vs'] for s in secs), sec_align)
new_hdr_off = sec_off + numsec*40
first_raw = min(s['rp'] for s in secs if s['rp'] > 0)
assert new_hdr_off+40 <= first_raw, f"no room for header: {new_hdr_off+40:#x} > {first_raw:#x}"
ptr_raw = align(len(d), file_align)
new_va = imagebase + new_rva
print(f"new section RVA={new_rva:#x} VA={new_va:#x} hdr_off={new_hdr_off:#x} ptr_raw={ptr_raw:#x}")

buf = bytearray()
buf += b'\x48\x83\xEC\x28'
ACQ = len(buf)
buf += b'\x31\xC0'
buf += b'\xBA\x01\x00\x00\x00'
cmp_at = len(buf)
buf += b'\xF0\x0F\xB1\x15'
cmp_disp_at = len(buf)
buf += b'\x00\x00\x00\x00'
jne_at = len(buf)
buf += b'\x75\x00'
call_at = len(buf)
buf += b'\xE8\x00\x00\x00\x00'
mov_at = len(buf)
buf += b'\xC7\x05'
mov_disp_at = len(buf)
buf += b'\x00\x00\x00\x00'
buf += b'\x00\x00\x00\x00'
buf += b'\x48\x83\xC4\x28'
buf += b'\xC3'
buf += b'\x90\x90\x90'
LOCK_OFF = len(buf)
buf += b'\x00\x00\x00\x00'
lock_va = new_va + LOCK_OFF
struct.pack_into('<i', buf, cmp_disp_at, lock_va - (new_va + cmp_at + 8))
buf[jne_at+1] = (ACQ - (jne_at + 2)) & 0xff
struct.pack_into('<i', buf, call_at+1, FUNC - (new_va + call_at + 5))
struct.pack_into('<i', buf, mov_disp_at, lock_va - (new_va + mov_at + 10))
cave = bytearray(0x200); cave[:len(buf)] = buf
print(f"cave len={len(buf)} lock_va={lock_va:#x}")

struct.pack_into('<8sIIIIIIHHI', d, new_hdr_off, b'.cave', 0x200, new_rva, 0x200, ptr_raw, 0, 0, 0, 0, 0xE0000020)
struct.pack_into('<H', d, e+6, numsec+1)
new_soi = align(new_rva + 0x200, sec_align)
struct.pack_into('<I', d, opt+56, new_soi)
print(f"size_of_image {size_of_image:#x} -> {new_soi:#x}")

for va in sites:
    off = rva2off(va - imagebase)
    assert d[off] == 0xe8
    struct.pack_into('<i', d, off+1, new_va - (va + 5))
    print(f"patched {va:#x} -> {new_va:#x}")

if len(d) < ptr_raw: d += b'\x00'*(ptr_raw-len(d))
d += cave
open(dst,'wb').write(d)
print("wrote", dst, "size", len(d))
