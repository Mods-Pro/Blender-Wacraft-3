"""Run repository regressions in separate background Blender processes.

External game assets are never bundled. Missing fixtures are SKIP unless
--require-fixtures is specified. See docs/verification/README.md.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
TESTS=[
    'test_blp_decoder.py','test_effects_render.py','test_material_nodes.py',
    'test_alpha_blend_render.py','test_material_priority.py','test_material_priority_animation.py',
    'test_chibang_render.py','test_material_sequence_isolation.py','test_mdl_parser.py',
    'test_mdx_animation_sequences.py','test_mdx_reforged.py','test_particle_animation.py',
    'test_particles.py','test_pipeline.py','test_render_semantics.py','test_sequence_sampling.py',
    'test_squirt_events.py','test_particle_sequence_switch.py','test_export_preview.py',
    'probe_salvation.py','verify_salvation_values.py','verify_effects_fixture.py',
    'test_initial_sequence_isolation.py','test_boneguard_effect_render.py','test_boneguard_textures.py',
    'test_color_preview.py','test_color_preview_operator.py','test_pre2_texture_alpha.py',
    'test_chibang2_render.py','test_color_preview_export.py','test_color_preview_legacy_export.py',
    'test_standard_glb.py','test_standard_animation.py',
]
FIXTURES={
    'test_mdl_parser.py':['123.mdl'],
    'test_chibang_render.py':['chibang1.mdx'],
    'test_mdx_animation_sequences.py':['2.mdx'],
    'test_particle_animation.py':['2 (95).mdx'],
    'test_pipeline.py':['2 (95).mdx','83.mdx','rifleman.mdx','chibang1.mdx','SalvationSpire.mdx'],
    'probe_salvation.py':['2.mdx'],'verify_salvation_values.py':['2.mdx'],
    'verify_effects_fixture.py':['2 (95).mdx'],
    'test_boneguard_effect_render.py':['boneguard.mdx'],
    'test_boneguard_textures.py':['boneguard.mdx'],
    'test_chibang2_render.py':['chibang2.mdx'],
    'test_color_preview_export.py':['chibang2.mdx'],
    'test_color_preview_legacy_export.py':['chibang2.mdx'],
}
RESOURCE_TESTS={'test_chibang2_render.py','test_color_preview_export.py','test_color_preview_legacy_export.py'}


def selected_tests(suite):
    # The MDL script retains its synthetic coverage; only full mode calls its
    # external truncated-file subcheck.
    return [name for name in TESTS if suite=='full' or name not in FIXTURES or name=='test_mdl_parser.py']


def has_skip_output(text):
    return bool(re.search(r'\bskip(?:ped)?\b',text,re.IGNORECASE))


def classify_result(code,text,require_fixtures):
    skipped=has_skip_output(text)
    if code!=0 or skipped and require_fixtures:
        return 'FAIL'
    return 'SKIP' if skipped else 'PASS'


def missing_fixtures(name,work,resources):
    missing=[str(work/asset) for asset in FIXTURES.get(name,[]) if not (work/asset).is_file()]
    if name in RESOURCE_TESTS and not (resources/'Textures/Star8.blp').is_file():
        missing.append(str(resources/'Textures/Star8.blp'))
    return missing


def conventional_path(path):
    text=str(path.resolve())
    if text.startswith('\\\\?\\UNC\\'): return Path('\\\\'+text[8:])
    if text.startswith('\\\\?\\'): return Path(text[4:])
    return Path(text)


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--blender',default=os.environ.get('BLENDER_EXE') or shutil.which('blender'))
    cli.add_argument('--suite',choices=('synthetic','full'),default='synthetic')
    cli.add_argument('--work-dir',type=Path,default=Path(os.environ.get('WC3_WORK_DIR',ROOT.parent/'Work')))
    cli.add_argument('--resource-dir',type=Path,default=Path(os.environ.get('WC3_RESOURCE_DIR',ROOT.parent/'Data')))
    cli.add_argument('--output',type=Path,default=ROOT/'.test-artifacts'/'regressions')
    cli.add_argument('--require-fixtures',action='store_true')
    cli.add_argument('--timeout',type=int,default=240)
    args=cli.parse_args(argv)
    if not args.blender or not Path(args.blender).is_file():
        cli.error('Supply an existing Blender executable with --blender or BLENDER_EXE')
    output=conventional_path(args.output);output.mkdir(parents=True,exist_ok=True)
    if (output/'results.json').exists():cli.error('Output already contains results.json; choose a fresh --output')
    temp=output/'temp';temp.mkdir(exist_ok=True)
    (ROOT/'.test-artifacts').mkdir(exist_ok=True)
    env=os.environ.copy();env['WC3_ADDON_ROOT']=str(ROOT)
    env['WC3_WORK_DIR']=str(args.work_dir.resolve());env['WC3_RESOURCE_DIR']=str(args.resource_dir.resolve())
    env['WC3_TEST_ARTIFACTS']=str(output/'fixture-output')
    env['WC3_TEST_SUITE']=args.suite
    env['TEMP']=env['TMP']=env['TMPDIR']=str(temp)
    records=[]
    for name in selected_tests(args.suite):
        script=ROOT/'tests'/name
        row={'script':name,'script_sha256':hashlib.sha256(script.read_bytes()).hexdigest()}
        missing=missing_fixtures(name,args.work_dir,args.resource_dir) if args.suite=='full' else []
        if missing:
            row.update(status='FAIL' if args.require_fixtures else 'SKIP',reason='Missing external fixtures',missing=missing)
        else:
            command=[str(Path(args.blender).resolve()),'--background','--factory-startup','--disable-autoexec',
                     '--python-exit-code','1','--python',str(script)]
            logfile=output/(name+'.log');started=time.monotonic()
            try:
                with logfile.open('w',encoding='utf8') as stream:
                    proc=subprocess.run(command,cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=args.timeout,check=False)
                code=proc.returncode
            except subprocess.TimeoutExpired:
                code='TIMEOUT'
            text=logfile.read_text(encoding='utf8',errors='replace')
            skipped=has_skip_output(text)
            status=classify_result(code,text,args.require_fixtures)
            row.update(status=status,exit_code=code,seconds=round(time.monotonic()-started,2),
                       command=command,log=str(logfile),has_skip_output=skipped)
        records.append(row)
        (output/'results.json').write_text(json.dumps(records,indent=2),encoding='utf8')
        print(name+': '+row['status']+' '+str(row.get('exit_code',row.get('reason',''))),flush=True)
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'io_scene_warcraft_3').iterdir()) if p.is_file()}
    (output/'source-hashes.json').write_text(json.dumps(hashes,indent=2),encoding='utf8')
    summary={status:sum(r['status']==status for r in records) for status in ('PASS','SKIP','FAIL')}
    summary.update(root=str(ROOT),suite=args.suite,work_dir=env['WC3_WORK_DIR'],resource_dir=env['WC3_RESOURCE_DIR'])
    (output/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    print('RESULT:',json.dumps(summary),flush=True)
    return int(summary['FAIL']>0)


if __name__=='__main__':
    raise SystemExit(main())
