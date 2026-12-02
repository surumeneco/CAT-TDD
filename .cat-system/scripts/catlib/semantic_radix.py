"""Exact positional code grammar; no implicit trim, casefold or host regex."""
def profile(op, args):
    """Decode literal grammar parameters from a Source operator AST.

    The proof profile supports up to 64 positions; this is not an input
    string Domain cap. All aliases are explicitly supplied by Source.
    """
    if op not in ('radix-match','radix-decode','radix-encode'):return None
    expected=4 if op=='radix-encode' else 5
    if len(args)!=expected or any(set(x)!={'literal'} for x in args[1:]):return None
    params=[x['literal'] for x in args[1:]]
    if op=='radix-encode':
        alphabet,width,prefix=params;aliases=alphabet
    else:alphabet,aliases,width,prefix=params
    if type(alphabet) is not str or type(aliases) is not str or type(prefix) is not str:return None
    if type(width) is not int or not 1<=width<=64 or not 2<=len(alphabet)==len(aliases):return None
    if len(set(alphabet))!=len(alphabet):return None
    digits={}
    for i,(a,b) in enumerate(zip(alphabet,aliases)):
        for ch in (a,b):
            if ch in digits and digits[ch]!=i:return None
            digits[ch]=i
    return alphabet,digits,width,prefix

def maximum(p):return len(p[0])**p[2]-1

def matches(p,text):
    alphabet,digits,width,prefix=p
    return type(text) is str and len(text)==len(prefix)+width and text.startswith(prefix) and all(ch in digits for ch in text[len(prefix):])

def decode(p,text):
    if not matches(p,text):raise ValueError('radix code does not match declared grammar')
    alphabet,digits,width,prefix=p
    n=0
    for ch in text[len(prefix):]:n=n*len(alphabet)+digits[ch]
    return n

def encode(p,n):
    alphabet,digits,width,prefix=p
    if type(n) is not int or not 0<=n<=maximum(p):raise ValueError('radix integer outside declared width')
    out=[]
    for _ in range(width):
        n,k=divmod(n,len(alphabet));out.append(alphabet[k])
    return prefix+''.join(reversed(out))

def match_atom(expr):
    return {'op':'radix-match','args':expr['args']}

def guard_matches(expr,guard):
    atom=match_atom(expr)
    def visit(g):
        if g==atom:return True
        op,children=g.get('op'),g.get('args',[])
        if op=='and':return any(visit(c) for c in children)
        if op=='or':return bool(children) and all(visit(c) for c in children)
        return False
    return visit(guard or {})
