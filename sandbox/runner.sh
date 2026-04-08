#!/bin/bash
cd /sandbox

python code.py > /sandbox/output/stdout.txt 2> /sandbox/output/stderr.txt
EXIT_CODE=$?

python -c "
import json, glob, os
files = (
    glob.glob('/sandbox/output/*.html') +
    glob.glob('/sandbox/output/*.png') +
    glob.glob('/sandbox/output/*.csv')
)
files = [f for f in files if os.path.basename(f) not in ('stdout.txt', 'stderr.txt', 'result.json')]
with open('/sandbox/output/result.json', 'w') as f:
    json.dump({'exit_code': $EXIT_CODE, 'output_files': files}, f)
"
