"""engine.py BFF DATA ROUNDS QUERY...: rivals.py's method for bff, fzf, bfzf and fzy, with input from a pipe and output to /dev/null."""
import os,random,statistics,subprocess,sys,time
H=os.path.dirname(os.path.abspath(__file__))+"/"
bff,data,rounds,qs=sys.argv[1],H+"data/"+sys.argv[2],int(sys.argv[3]),sys.argv[4:]
T={"bff":[bff,"--filter"],"fzf":["fzf","--filter"],"bfzf":[H+"bin/bfzf-head","-f"],"fzy":[H+"rivals/fzy/fzy","-e"]}
env={k:v for k,v in os.environ.items() if not k.startswith("FZF_")}
def once(a):
    s=subprocess.Popen(["cat",data],stdout=subprocess.PIPE); o=open("/dev/null","wb")
    t=time.perf_counter(); p=subprocess.Popen(a,stdin=s.stdout,stdout=o,stderr=subprocess.DEVNULL,env=env); s.stdout.close()
    _,st,ru=os.wait4(p.pid,0); w=time.perf_counter()-t; p.returncode=0; s.wait()
    return w*1e3,(ru.ru_utime+ru.ru_stime)*1e3,ru.ru_maxrss/1e6
print(sys.argv[2],"load",os.getloadavg()[0])
for q in qs:
    R={t:[] for t in T}
    for _ in range(rounds):
        for t in random.sample(list(T),len(T)): R[t].append(once(T[t]+[q]))
    print(f"{q:12}"," | ".join("%s %.0f ms cpu %.0f rss %.0f"%(t,*[statistics.median(c) for c in zip(*x)]) for t,x in R.items()),flush=True)
