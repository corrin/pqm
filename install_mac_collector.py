"""Install the kitchen Mac's user LaunchAgent from ~/.pqm-activity."""
import os
import plistlib
import subprocess
import sys
from mac_jobs import install as install_job
from pathlib import Path

root = Path.home()/'.pqm-activity'
os.umask(0o077)
# The interactive Chrome and the unattended reader must use the same macOS keychain.
browser = root/'strava-sync/strava_sync/browser.py'
src = browser.read_text()
if 'ignore_default_args=' not in src:
    if src.count('headless=True,') != 1:
        raise RuntimeError('Check strava-sync browser support')
    browser.write_text(src.replace('headless=True,', 'headless=True,\n                '
                                   'ignore_default_args=["--use-mock-keychain", "--password-store=basic"],'))
name = 'local.pqm.collector'
domain = f'gui/{os.getuid()}'
path = Path.home()/'Library/LaunchAgents'/f'{name}.plist'
spec = dict(Label=name, ProgramArguments=[sys.executable, str(root/'collector.py')],
            RunAtLoad=True, StartCalendarInterval=[dict(Minute=25)],
            StandardOutPath=str(root/'collector.log'), StandardErrorPath=str(root/'collector-errors.log'))
def install(settings):
    target = path.with_name(settings['Label']+'.plist')
    target.write_bytes(plistlib.dumps(settings))
    subprocess.run(['launchctl','bootout',domain+'/'+settings['Label']],check=False,capture_output=True)
    subprocess.run(['launchctl','bootstrap',domain,str(target)],check=True)


install(dict(Label='local.pqm.foreground', ProgramArguments=[sys.executable,str(root/'foreground.py')],
             RunAtLoad=True, KeepAlive=True, Umask=0o077, StandardErrorPath=str(root/'foreground.log')))
install(spec)
install(dict(Label='local.pqm.strava', WorkingDirectory=str(root), Umask=0o077,
             ProgramArguments=[str(root/'strava-sync/.venv/bin/python'),str(root/'strava_feed.py')],
             StartCalendarInterval=[dict(Hour=h,Minute=5) for h in (5,17)],
             StandardOutPath=str(root/'strava.log'), StandardErrorPath=str(root/'strava.log')))

install_job("watch")
install_job("imports")
if (root/"facebook-env/bridge-updated").is_file():
    install_job("facebook")
