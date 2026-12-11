"""Exact fixed-position ASCII subset of ECMAScript RegExp, plus ASCII mapping.

Only explicit anchors, ASCII alphanumeric literals/ranges, literal '-' and
'_', fixed repetitions, and the legacy non-Unicode i flag are admitted. No
host regex evaluation, Unicode case folding, coercion or implicit trimming.
"""
import re
import string

ALNUM=frozenset(string.ascii_letters+string.digits)
LOWER=str.maketrans(string.ascii_uppercase,string.ascii_lowercase)
MAX_WIDTH=4096  # Profile admission bound, not a string Domain constraint.


def profile(pattern,flags):
    if type(pattern) is not str or type(flags) is not str or flags not in ('','i'):
        return None
    if not pattern.startswith('^') or not pattern.endswith('$'):return None
    text=pattern[1:-1];i=0;runs=[];width=0
    while i<len(text):
        ch=text[i];i+=1
        if ch=='[':
            end=text.find(']',i)
            if end<0:return None
            contents=text[i:end];i=end+1;chars=set();j=0
            while j<len(contents):
                a=contents[j];j+=1
                if a not in ALNUM:return None
                if j<len(contents) and contents[j]=='-':
                    if j+1>=len(contents):return None
                    b=contents[j+1];j+=2
                    if b not in ALNUM or ord(a)>ord(b):return None
                    selected={chr(n) for n in range(ord(a),ord(b)+1)}
                    if not selected<=ALNUM:return None
                    chars.update(selected)
                else:chars.add(a)
            if not chars:return None
        elif ch in ALNUM or ch in '-_':chars={ch}
        else:return None
        count=1
        if i<len(text) and text[i]=='{':
            end=text.find('}',i+1)
            if end<0:return None
            token=text[i+1:end];i=end+1
            if not re.fullmatch(r'[0-9]{1,4}',token):return None
            count=int(token)
        width+=count
        if width>MAX_WIDTH:return None
        # ECMAScript's non-Unicode ignoreCase never maps a non-ASCII input
        # into an ASCII character class. All admitted atoms are ASCII.
        if flags=='i':chars.update(c.swapcase() for c in tuple(chars) if c in ALNUM)
        runs.append((frozenset(chars),count))
    return tuple(runs)


def expression_profile(args):
    if len(args)!=3 or any(set(a)!={'literal'} for a in args[1:]):return None
    return profile(args[1]['literal'],args[2]['literal'])


def matches(grammar,value):
    if type(value) is not str:raise ValueError('ECMAScript lexical test requires a string')
    # An admitted successful match has only ASCII code units, so Python
    # character count is equivalent on all successful inputs. Anchored '$'
    # without the m flag requires end of input, not before a final newline.
    if len(value)!=sum(count for _,count in grammar):return False
    pos=0
    for chars,count in grammar:
        if any(ch not in chars for ch in value[pos:pos+count]):return False
        pos+=count
    return True


def witnesses(grammar):
    # Prefer an uppercase member when present so an ASCII mapping Effect
    # has an observable changing witness (not merely an identity sample).
    def first(chars):
        upper=chars.intersection(string.ascii_uppercase)
        return min(upper) if upper else min(chars)
    return [''.join(first(chars)*count for chars,count in grammar),
            ''.join(max(chars)*count for chars,count in grammar),'x' if sum(count for _,count in grammar)==0 else '']


def ascii_lower(value):
    if type(value) is not str:raise ValueError('ASCII mapping requires a string')
    return value.translate(LOWER)
