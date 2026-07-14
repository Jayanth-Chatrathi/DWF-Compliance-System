from proper_w2d_parser import parse_w2d_file

w2d_path = r'c:\Users\navya\DWF-Compliance-System\output\extracted\com.autodesk.dwf.ePlot_0F80BE18-9B14-4534-B7E0-F3E65A3652A5\0B52139F-B044-49F9-A7AB-A99BD2A4D898.w2d'
commands, _ = parse_w2d_file(w2d_path)

geometry_commands = [c for c in commands if c.type_name in ['LINE', 'POLYLINE', 'CIRCLE']]

# Find coordinate ranges
all_coords = []
for cmd in geometry_commands:
    if cmd.type_name in ['LINE', 'POLYLINE']:
        for p in cmd.points:
            all_coords.append((p.x, p.y))
    elif cmd.type_name == 'CIRCLE':
        all_coords.append((cmd.points[0].x, cmd.points[0].y))

xs = [c[0] for c in all_coords]
ys = [c[1] for c in all_coords]

print(f'Total coordinates: {len(all_coords)}')
print(f'X range: {min(xs):.0f} to {max(xs):.0f}')
print(f'Y range: {min(ys):.0f} to {max(ys):.0f}')
print()

# Check for outliers
normal_xs = [x for x in xs if abs(x) < 1000000]
normal_ys = [y for y in ys if abs(y) < 1000000]
print(f'Normal X coords (< 1M): {len(normal_xs)}')
print(f'Normal Y coords (< 1M): {len(normal_ys)}')
if normal_xs:
    print(f'  Normal X range: {min(normal_xs):.0f} to {max(normal_xs):.0f}')
if normal_ys:
    print(f'  Normal Y range: {min(normal_ys):.0f} to {max(normal_ys):.0f}')

# Count outliers
outlier_x = [x for x in xs if abs(x) >= 1000000]
outlier_y = [y for y in ys if abs(y) >= 1000000]
print(f'Outlier X coords (>= 1M): {len(outlier_x)}')
print(f'Outlier Y coords (>= 1M): {len(outlier_y)}')
