"""Build a small, deterministic legacy-addon ZIP from current repository source."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def package_version(package):
    tree=ast.parse((package/'__init__.py').read_text(encoding='utf8'))
    info=next(ast.literal_eval(node.value) for node in tree.body
              if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='bl_info' for t in node.targets))
    version='.'.join(map(str,info['version']))
    manifest=(package/'blender_manifest.toml').read_text(encoding='utf8')
    declared=re.search(r'^version\s*=\s*"([^"]+)"',manifest,re.M)
    if not declared or declared.group(1)!=version:
        raise ValueError('bl_info and blender_manifest.toml versions do not agree')
    return version


def build(output):
    package=ROOT/'io_scene_warcraft_3'
    version=package_version(package)
    paths=sorted(package.glob('*.py'))+[package/'blender_manifest.toml']
    if not all(p.is_file() for p in paths) or not paths:
        raise ValueError('missing package sources')
    members={f'io_scene_warcraft_3/{p.name}':p.read_bytes() for p in paths}
    members['io_scene_warcraft_3/LICENSE']=(ROOT/'LICENSE').read_bytes()
    output.mkdir(parents=True,exist_ok=True)
    target=output/'io_scene_warcraft_3.zip'
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name,data in sorted(members.items()):
            entry=zipfile.ZipInfo(name,date_time=(2020,1,1,0,0,0))
            entry.compress_type=zipfile.ZIP_DEFLATED
            entry.external_attr=0o100644 << 16
            archive.writestr(entry,data)
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist())==set(members)
        assert all(archive.read(name)==data for name,data in members.items())
    sha=hashlib.sha256(target.read_bytes()).hexdigest()
    (output/'SHA256SUMS').write_text(f'{sha}  {target.name}\n',encoding='utf8')
    report={'version':version,'archive':target.name,'bytes':target.stat().st_size,'sha256':sha,
            'members':{n:hashlib.sha256(v).hexdigest() for n,v in sorted(members.items())}}
    (output/'build-manifest.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps(report,indent=2))
    return target


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'dist')
    args=parser.parse_args()
    build(args.output.resolve())
