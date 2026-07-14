import subprocess
import json
import sys

with open('../output/cad_model.json') as f:
    data = json.load(f)

num_docs = len(data.get('documents', []))
print('Generating corrected SVGs for %d documents...\n' % num_docs)

total_elements = 0
for i in range(num_docs):
    # Run without capturing output (write to stdout directly)
    result = subprocess.run(
        ['python', 'generate_svg.py', '../output/cad_model.json', 
         '-o', '../output/visualization_doc%d.svg' % i, '--doc', str(i)],
        capture_output=False
    )
    if result.returncode == 0:
        print('  OK Document %2d' % i)
        total_elements += 1
    else:
        print('  ERROR Document %2d' % i)

print('\nAll SVGs regenerated!')



