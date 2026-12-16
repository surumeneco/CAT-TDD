"""Closed RFC1950/1951 byte relation, independent of the product decoder.

The finite input, finite Huffman alphabets and bounded back-reference
distance define exact values. A declared output bound is a relation
parameter; the separate host resource cap is never an invalid verdict.
"""
import zlib

PROFILE='rfc1950-1951/closed'
RESULT='union<record<kind:enum{ok},data:bytes>,record<kind:enum{invalid}>,record<kind:enum{dictionary-required}>,record<kind:enum{output-limit}>,record<kind:enum{unproved}>>'
HOST_MAX=64*1024*1024

class Invalid(Exception):pass
class OutputLimit(Exception):pass
class Unproved(Exception):pass


class Bits:
    def __init__(self, data):
        self.data=data;self.pos=0
    def read(self,n):
        if self.pos+n>8*len(self.data):raise Invalid()
        v=0
        for i in range(n):
            v|=((self.data[self.pos//8]>>(self.pos%8))&1)<<i
            self.pos+=1
        return v
    def align(self):
        self.pos=(self.pos+7)//8*8
    def octets(self,n):
        self.align();p=self.pos//8
        if p+n>len(self.data):raise Invalid()
        self.pos+=8*n
        return self.data[p:p+n]


class Huffman:
    def __init__(self,lengths,*,single=False,empty=False):
        counts=[0]*16
        for n in lengths:
            if not 0<=n<=15:raise Invalid()
            if n:counts[n]+=1
        used=sum(counts)
        if not used and empty:self.codes={};self.maximum=0;return
        left=1;next_code=[0]*16;code=0
        for n in range(1,16):
            left=2*left-counts[n]
            if left<0:raise Invalid()
            code=(code+counts[n-1])*2;next_code[n]=code
        # A singleton alphabet is encoded as one one-bit code. Otherwise
        # the canonical alphabet must be complete; an empty distance
        # alphabet is usable only when no length/distance pair occurs.
        if not used or (left and not(single and used==1 and counts[1]==1)):raise Invalid()
        self.codes={};self.maximum=max(lengths)
        for sym,n in enumerate(lengths):
            if n:self.codes[n,next_code[n]]=sym;next_code[n]+=1
    def symbol(self,bits):
        code=0
        for n in range(1,self.maximum+1):
            # Unlike little-endian integer fields, Huffman codes are
            # packed most-significant code bit first.
            code=code*2+bits.read(1)
            if (n,code) in self.codes:return self.codes[n,code]
        raise Invalid()


_FIXED_LIT=Huffman([8]*144+[9]*112+[7]*24+[8]*8)
_FIXED_DIST=Huffman([5]*32)
_ORDER=(16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15)
_LENGTH_BASE=(3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258)
_LENGTH_EXTRA=(0,)*8+(1,)*4+(2,)*4+(3,)*4+(4,)*4+(5,)*4+(0,)
_DIST_BASE=(1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577)
_DIST_EXTRA=(0,)*4+tuple(n for n in range(1,14) for _ in range(2))


def dynamic(bits):
    nl=bits.read(5)+257;nd=bits.read(5)+1;nc=bits.read(4)+4
    if nl>286:raise Invalid()
    cs=[0]*19
    for i in range(nc):cs[_ORDER[i]]=bits.read(3)
    decoder=Huffman(cs)
    lengths=[]
    while len(lengths)<nl+nd:
        sym=decoder.symbol(bits)
        if sym<=15:lengths.append(sym)
        elif sym==16:
            if not lengths:raise Invalid()
            lengths.extend([lengths[-1]]*(bits.read(2)+3))
        elif sym==17:lengths.extend([0]*(bits.read(3)+3))
        else:lengths.extend([0]*(bits.read(7)+11))
        if len(lengths)>nl+nd:raise Invalid()
    if not lengths[256]:raise Invalid()
    return Huffman(lengths[:nl],single=True),Huffman(lengths[nl:],single=True,empty=True)


def decode(raw,limit):
    def status(kind):return {'kind':kind}
    if len(raw)<2:return status('invalid')
    cmf,flg=raw[:2]
    if cmf&15!=8 or cmf>>4>7 or (cmf*256+flg)%31:return status('invalid')
    if flg&32:
        # The dictionary identifier itself must be present. The stream is
        # not closed, even if a dictionary happens to exist on the host.
        return status('dictionary-required' if len(raw)>=6 else 'invalid')
    if len(raw)<6:return status('invalid')
    window=1<<((cmf>>4)+8);bits=Bits(raw[2:-4]);out=bytearray()
    def capacity(n):
        if len(out)+n>limit:raise OutputLimit()
        if len(out)+n>HOST_MAX:raise Unproved()
    try:
        final=0
        while not final:
            final=bits.read(1);kind=bits.read(2)
            if kind==0:
                bits.align();n=bits.read(16)
                if bits.read(16)!=(n^65535):raise Invalid()
                payload=bits.octets(n);capacity(n);out.extend(payload);continue
            if kind==1:lit,dist=_FIXED_LIT,_FIXED_DIST
            elif kind==2:lit,dist=dynamic(bits)
            else:raise Invalid()
            while True:
                sym=lit.symbol(bits)
                if sym<256:capacity(1);out.append(sym);continue
                if sym==256:break
                if sym>285:raise Invalid()
                i=sym-257
                n=_LENGTH_BASE[i]+bits.read(_LENGTH_EXTRA[i])
                ds=dist.symbol(bits)
                if ds>=30:raise Invalid()
                distance=_DIST_BASE[ds]+bits.read(_DIST_EXTRA[ds])
                if distance>window or distance>len(out):raise Invalid()
                capacity(n)
                for _ in range(n):out.append(out[-distance])
        bits.align()
        if bits.pos!=len(bits.data)*8:raise Invalid()
        if zlib.adler32(out)!=int.from_bytes(raw[-4:],'big'):raise Invalid()
        return {'kind':'ok','data':list(out)}
    except Invalid:return status('invalid')
    except OutputLimit:return status('output-limit')
    except (Unproved,MemoryError):return status('unproved')
