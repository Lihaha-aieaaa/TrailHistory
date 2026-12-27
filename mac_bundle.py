"""Build an Apple Silicon application from a staged, versioned desktop runtime."""
import importlib.util,json,plistlib,re,subprocess,tarfile,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent
IDENTIFIER='org.trailhistory.desktop'
MINIMUM='12.0'

def run(*args):
    subprocess.run(args,check=True,cwd=ROOT)

def build(folder,runtime,version):
    match=re.fullmatch(r'(\d+\.\d+\.\d+)(?:-(beta|rc)\.(\d+))?',version)
    if not match:raise ValueError('Unknown app version')
    core,kind,serial=match.groups()
    build=json.loads((ROOT/'manifest.json').read_bytes()).get('build',1)
    bundle=folder.parent/'TrailHistory.app'
    contents=bundle/'Contents'
    mac=contents/'MacOS'
    resources=contents/'Resources'
    mac.mkdir(parents=True)
    resources.mkdir()
    info=dict(CFBundleName='TrailHistory',CFBundleDisplayName='TrailHistory',CFBundleExecutable='TrailHistory',
              CFBundleIconFile='TrailHistory.icns',CFBundleIdentifier=IDENTIFIER,CFBundlePackageType='APPL',
              CFBundleInfoDictionaryVersion='6.0',CFBundleShortVersionString=core,TrailHistoryVersion=version,
              CFBundleVersion=core+({'beta':'b','rc':'fc'}[kind]+str(int(serial)*10+build) if kind else ''),
              TrailHistoryBuild=build,
              LSMinimumSystemVersion=MINIMUM,NSHighResolutionCapable=True,NSPrincipalClass='NSApplication',
              NSHumanReadableCopyright='TrailHistory · '+version,
              NSDocumentsFolderUsageDescription='Record only the selected source folders in your local project history.')
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    with tempfile.TemporaryDirectory() as temp:
        spec=importlib.util.spec_from_file_location('artwork',ROOT/'artwork.py')
        artwork=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(artwork)
        iconset=Path(temp)/'TrailHistory.iconset'
        iconset.mkdir()
        compiler=['/usr/bin/xcrun','swiftc','-target','arm64-apple-macosx'+MINIMUM,'-swift-version','5',
                  '-file-prefix-map',str(ROOT)+'=.']
        run(*compiler,'-O','MacApp.swift','MacTimeline.swift','MacAgents.swift','-o',mac/'TrailHistory')
        artwork.iconset(iconset)
        (resources/'Route.png').write_bytes(artwork.png(64,True))
        run('/usr/bin/iconutil','-c','icns',iconset,'-o',resources/'TrailHistory.icns')
    with tarfile.open(runtime) as archive:
        archive.extractall(folder,filter='data')
        # Extraction honours umask. Restore the pinned read and execution bits before signing.
        for item in archive.getmembers():
            if item.isfile():(folder/item.name).chmod(item.mode&0o755)
    folder.rename(resources/'TrailHistory')
    # No Developer ID, entitlements, ad-hoc rewriting of nested binaries, or external signing service.
    run('/usr/bin/codesign','--force','--timestamp=none','--sign','-',bundle)
    run('/usr/bin/codesign','--verify','--strict',bundle)
    return bundle
