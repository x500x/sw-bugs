import sys, struct
path = sys.argv[1]
FUNC = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x3cac3710
data = open(path, 'rb').read()
e = struct.unpack_from('<I', data, 0x3C)[0]; coff = e+4
numsec, optsize = struct.unpack_from('<H', data, coff+2)[0], struct.unpack_from('<H', data, coff+16)[0]
opt = coff+20; magic = struct.unpack_from('<H', data, opt)[0]
imagebase = struct.unpack_from('<Q', data, opt+24)[0] if magic == 0x20b else struct.unpack_from('<I', data, opt+28)[0]
sec_off = opt+optsize
secs = []
for i in range(numsec):
    o = sec_off+i*40
    nm = data[o:o+8].rstrip(b'\0').decode('latin1')
    vsize, vaddr, rawsize, rawptr = struct.unpack_from('<IIII', data, o+8)
    chars = struct.unpack_from('<I', data, o+36)[0]
    secs.append(dict(name=nm, vs=vsize, va=vaddr, rs=rawsize, rp=rawptr, chars=chars, hdr=o))
def rva2off(rva):
    for s in secs:
        if s['va'] <= rva < s['va']+max(s['vs'], s['rs']): return s['rp']+(rva-s['va'])
    return None
print(f"imagebase={imagebase:#x}")
for s in secs:
    print(f"  {s['name']:8} VA={imagebase+s['va']:#x} vsize={s['vs']:#x} rawptr={s['rp']:#x} rawsize={s['rs']:#x} chars={s['chars']:#x} hdrfileoff={s['hdr']:#x}")

text = next(s for s in secs if s['name']=='.text')
tb = data[text['rp']:text['rp']+text['rs']]; tva = imagebase+text['va']; n=len(tb)

# all e8 call sites -> FUNC
print(f"\ncall sites (e8) -> {FUNC:#x}:")
sites=[]
i=0
while i < n-5:
    if tb[i]==0xe8:
        tgt = tva+i+5+struct.unpack_from('<i', tb, i+1)[0]
        if tgt==FUNC:
            sites.append(tva+i)
            print(f"  {tva+i:#x}  bytes={tb[i:i+5].hex()}")
    i+=1
print(f"  total {len(sites)}")

# CC runs >= 48 in .text
print("\nCC(int3) runs >=48 in .text:")
i=0; runs=[]
while i<n:
    if tb[i]==0xcc:
        j=i
        while j<n and tb[j]==0xcc: j+=1
        if j-i>=48: runs.append((tva+i, j-i))
        i=j
    else: i+=1
for va,ln in runs[:15]:
    print(f"  VA {va:#x} len {ln}")
if not runs: print("  none")

# zero runs >= 32 in .text (possible padding)
print("\nzero runs >=32 in .text:")
i=0; zr=[]
while i<n:
    if tb[i]==0:
        j=i
        while j<n and tb[j]==0: j+=1
        if j-i>=32: zr.append((tva+i, j-i))
        i=j
    else: i+=1
for va,ln in zr[:10]: print(f"  VA {va:#x} len {ln}")
if not zr: print("  none")

# zero runs in .data >= 16
data_sec = next((s for s in secs if s['name']=='.data'), None)
if data_sec:
    db = data[data_sec['rp']:data_sec['rp']+data_sec['rs']]; dva = imagebase+data_sec['va']; m=len(db)
    print("\nzero runs >=16 in .data:")
    i=0; dr=[]
    while i<m:
        if db[i]==0:
            j=i
            while j<m and db[j]==0: j+=1
            if j-i>=16: dr.append((dva+i, j-i))
            i=j
        else: i+=1
    dr.sort(key=lambda x:-x[1])
    for va,ln in dr[:8]: print(f"  VA {va:#x} len {ln}")
