import json,sys
a,b=(json.load(open(p)) for p in sys.argv[1:3])
def walk(x,y,p=""):
    if isinstance(x,dict) and isinstance(y,dict):
        for k in sorted(set(x)|set(y)): walk(x.get(k,"<absent>"),y.get(k,"<absent>"),p+"/"+k)
    elif x!=y: print("DIFF",p,json.dumps(x)[:220],"->",json.dumps(y)[:220])
walk(a,b); print("compared",sys.argv[1:3],"equal" if a==b else "see differences")
