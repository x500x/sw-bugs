import sys, struct
src = sys.argv[1]; dst = sys.argv[2]
FUNC = 0x3cac3710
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
print(f"imagebase={imagebase:#x} sec_align={sec_align:#x} file_align={file_align:#x} size_of_image={size_of_image:#x} numsec={numsec}")

# new section
new_rva = align(max(s['va']+s['vs'] for s in secs), sec_align)
new_hdr_off = sec_off + numsec*40
first_raw = min(s['rp'] for s in secs)
assert new_hdr_off+40 <= first_raw, f"no room for header: {new_hdr_off+40:#x} > {first_raw:#x}"
ptr_raw = align(len(d), file_align)
new_va = imagebase + new_rva
print(f"new section RVA={new_rva:#x} VA={new_va:#x} hdr_off={new_hdr_off:#x} ptr_raw={ptr_raw:#x}")

# build cave code
cave = bytearray(0x200)
buf = bytearray()
buf += b'\x48\x83\xEC\x28'          # 0  sub rsp,28h
ACQ = len(buf)                       # 4
buf += b'\x31\xC0'                   # xor eax,eax
buf += b'\xBA\x01\x00\x00\x00'       # mov edx,1
cmp_at = len(buf)                    # 11
buf += b'\xF0\x0F\xB1\x15'           # lock cmpxchg [rip+d],edx
cmp_disp_at = len(buf)
buf += b'\x00\x00\x00\x00'
jne_at = len(buf)                    # 19
buf += b'\x75\x00'
call_at = len(buf)                   # 21
buf += b'\xE8\x00\x00\x00\x00'
mov_at = len(buf)                    # 26
buf += b'\xC7\x05'
mov_disp_at = len(buf)
buf += b'\x00\x00\x00\x00'
buf += b'\x00\x00\x00\x00'           # imm32=0
buf += b'\x48\x83\xC4\x28'           # add rsp,28h
buf += b'\xC3'                       # ret
buf += b'\x90\x90\x90'               # pad
LOCK_OFF = len(buf)                  # 44
buf += b'\x00\x00\x00\x00'           # lock dword
assert LOCK_OFF == 44
lock_va = new_va + LOCK_OFF
# fill disp/rel
struct.pack_into('<i', buf, cmp_disp_at, lock_va - (new_va + cmp_at + 8))
buf[jne_at+1] = (ACQ - (jne_at + 2)) & 0xff
struct.pack_into('<i', buf, call_at+1, FUNC - (new_va + call_at + 5))
struct.pack_into('<i', buf, mov_disp_at, lock_va - (new_va + mov_at + 10))
cave[:len(buf)] = buf
print(f"cave code len={len(buf)} lock_va={lock_va:#x}")

# write new section header
struct.pack_into('<8sIIIIIIHHI', d, new_hdr_off, b'.cave', 0x200, new_rva, 0x200, ptr_raw, 0, 0, 0, 0, 0xE0000020)
# update numsec and size_of_image
struct.pack_into('<H', d, e+6, numsec+1)
new_soi = align(new_rva + 0x200, sec_align)
struct.pack_into('<I', d, opt+56, new_soi)
print(f"size_of_image {size_of_image:#x} -> {new_soi:#x}")

# patch call sites
sites = [0x3cabf7c7, 0x3cabf8b7, 0x3cac456f]
for va in sites:
    off = rva2off(va - imagebase)
    assert d[off] == 0xe8, f"site {va:#x} not e8"
    struct.pack_into('<i', d, off+1, new_va - (va + 5))
    print(f"patched call site {va:#x} -> cave {new_va:#x}")

# pad file to ptr_raw, then append section
if len(d) < ptr_raw: d += b'\x00'*(ptr_raw - len(d))
d += cave
open(dst, 'wb').write(d)
print("wrote", dst, "size", len(d))
