"""Non-interactive login entry point for Windows and XDG desktops."""
import json,subprocess,sys
from pathlib import Path

def main():
    base=Path(__file__).resolve().parent
    if any((base/name).exists() for name in ('uninstalled','maintenance')):return
    cfg=json.loads((base/'settings.json').read_bytes())
    if not cfg.get('autostart'):return
    with (base/'watch.log').open('ab') as log:
        subprocess.run([cfg['python'],'-IB',base/'recorder.py','start'],cwd=base,check=True,stdout=log,stderr=log)
        if cfg.get('updates'):
            subprocess.run([cfg['python'],'-IB',base/'update.py','--scheduled'],cwd=base,stdout=log,stderr=log)
if __name__=='__main__':main()
