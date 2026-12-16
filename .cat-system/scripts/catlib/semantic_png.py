"""PNG Third Edition uncompressed frame scanline value relation.

Container/chunk rules (including APNG frame placement), compression stream
extent, metadata, and product format/MIME policies are separate relations.
"""
PROFILE='png-3/scanlines'
HEADER='record<width:integer[1..2147483647],height:integer[1..2147483647],depth:integer[1..16],color:integer[0..255],interlace:integer[0..1],palette_size:nullable<integer[1..256]>>'

CHANNELS={0:1,2:3,3:1,4:2,6:4}
DEPTHS={0:{1,2,4,8,16},2:{8,16},3:{1,2,4,8},4:{8,16},6:{8,16}}
ADAM7=((0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2))


def _paeth(a,b,c):
    p=a+b-c
    da,db,dc=abs(p-a),abs(p-b),abs(p-c)
    return a if da<=db and da<=dc else b if db<=dc else c


def _size(size,start,step):
    return max(0,(size-start+step-1)//step)


def valid_scanlines(raw,header):
    width,height,depth,color,mode,palette=(header[k] for k in ('width','height','depth','color','interlace','palette_size'))
    if depth not in DEPTHS.get(color,()):return False
    if color==3 and (palette is None or palette>1<<depth):return False
    chunks=ADAM7 if mode else ((0,0,1,1),)
    passes=[]
    for x,y,dx,dy in chunks:
        w,h=_size(width,x,dx),_size(height,y,dy)
        if w and h:passes.append((w,h,(w*depth*CHANNELS[color]+7)//8))
    # The exact extent is known from the header for every pass, including
    # zero-size passes. Check before any per-row allocation/iteration.
    if sum(h*(row_bytes+1) for _,h,row_bytes in passes)!=len(raw):return False
    pos=0
    for w,h,row_bytes in passes:
        # Nonindexed samples fill their declared bit depth by construction;
        # only indexed color has a further per-pixel membership requirement.
        previous=bytearray(row_bytes) if color==3 else None
        for _ in range(h):
            kind=raw[pos];pos+=1
            if kind>4:return False
            if color==3:
                # Indexed color uses one packed sample per pixel. The
                # PNG filter's bytes-per-pixel is one for 1/2/4/8-bit indices.
                row=bytearray(raw[pos:pos+row_bytes])
                for i in range(row_bytes):
                    a=row[i-1] if i else 0
                    b=previous[i];c=previous[i-1] if i else 0
                    pred=(0,a,b,(a+b)//2,_paeth(a,b,c))[kind]
                    row[i]=(row[i]+pred)%256
                mask=(1<<depth)-1
                # Ignore unused low bits at the end of packed scanlines.
                for pixel in range(w):
                    bit=pixel*depth
                    if ((row[bit//8]>>(8-depth-bit%8))&mask)>=palette:return False
                previous=row
            pos+=row_bytes
    return True
