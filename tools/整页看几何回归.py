import os,sys,time,ctypes
sys.path.insert(0,r"src")
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass
os.environ["APPDATA"]=os.path.join(os.environ["TEMP"],"gw_probe6")
import main, tkinter as tk
try: root=main.TkinterDnD.Tk()
except Exception: root=tk.Tk()
r=main.App(root)
def pump(s):
    e=time.time()+s
    while time.time()<e:
        r.root.update(); time.sleep(0.02)
def snap():
    names=["head","step_wrap","body","foot","left_box","panel","pv","pv_shell","struct_panel","drop_box","inner","cta","back_btn"]
    d={}
    for n in names:
        w=getattr(r,n,None)
        if w is None: continue
        try:
            d[n]=(w.winfo_x(),w.winfo_y(),w.winfo_width(),w.winfo_height(),w.winfo_ismapped())
        except Exception: pass
    d["_p3"]=tuple(r.pages["prev"].grid_info().get(k) for k in ("row","column"))
    return d
def diff(a,b):
    out=[]
    for k in a:
        if k.startswith("_"): continue
        if a[k]!=b.get(k): out.append("%s %s -> %s"%(k,a[k],b.get(k)))
    return out
pump(1.0); r.root.geometry("1360x880+0+0"); pump(1.0)
r.add_paths([os.path.join(os.environ["TEMP"],"文稿台示例-通知.docx")]); pump(1.2)
for step in (0,1,2):
    if step: 
        r.wiz.act("next") if step==1 else None
        pump(0.8)
        if step==2:
            r.start()
            for _ in range(80):
                pump(0.25)
                if not r.wiz.busy: break
            pump(1.0)
            r.show_step(2)
        else:
            r.show_step(1)
        pump(1.5)
    a=snap()
    r.toggle_fullscreen(True); pump(1.8)
    r.toggle_fullscreen(False); pump(2.2)
    b=snap()
    print("STEP",step,"FS-DIFF",diff(a,b) or "none")
os._exit(0)

