"""Build the Messenger helper from pinned upstream releases."""
import os
import shutil
from pathlib import Path
from subprocess import check_output, run
from tempfile import TemporaryDirectory

from pqm_runtime import ROOT


def checkout(directory, repository, tag, commit):
    run(["git","clone","-q","--depth","1","--branch",tag,
         f"https://github.com/{repository}.git",str(directory)],check=True)
    if check_output(["git","rev-parse","HEAD"],cwd=directory,text=True).strip()!=commit:
        raise RuntimeError("Unexpected release commit")


def build():
    os.umask(0o077)
    (ROOT/"facebook-env").mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=ROOT) as work:
        src = Path(work)/"src"
        checkout(src,"m008v/fbchat-v2","v2.4.2","273de616799010601d41ec517a1c72059b0e7d90")
        bridge = src/"bridge-e2ee"
        checkout(bridge/"meta","mautrix/meta","v0.2612.0","45192fc35cf42cbd19fea608a60b6d189ede4394")
        # Go ignores replace directives from dependencies.
        run(["go","mod","edit","-replace=github.com/imroc/req/v3=github.com/beeper/req/v3@v3.0.0-20261112020631-42bebc180e13"],
            cwd=bridge,check=True)
        shutil.copyfile(Path(__file__).with_name("messenger_store.go"),bridge/"bridge/messenger_store.go")
        run(["go","test","-mod=mod","./bridge"],cwd=bridge,check=True,
            env=dict(os.environ, GOEXPERIMENT="jsonv2"))
        output = Path(work)/"bridge"
        run(["go","build","-mod=mod","-o",str(output),"."],cwd=bridge,check=True,
            env=dict(os.environ, GOEXPERIMENT="jsonv2"))
        output.replace(ROOT/"facebook-env/bridge-updated")


if __name__ == "__main__":
    build()
