// Build real directory nodes; a path can appear independently in each Git scope.
export function buildFileTree(files) {
  const root = { children: new Map(), count: 0 };
  for (const file of files) {
    const parts = file.path.split("/");
    let node = root;
    node.count++;
    parts.forEach((name, index) => {
      const path = parts.slice(0, index + 1).join("/");
      if (!node.children.has(name))
        node.children.set(name, { name, path, count: 0, children: new Map() });
      node = node.children.get(name);
      node.count++;
      if (index === parts.length - 1) node.file = file;
    });
  }
  const sorted = (node) => [...node.children.values()]
    .sort((a, b) => Number(Boolean(a.file)) - Number(Boolean(b.file)) || a.name.localeCompare(b.name, undefined, { numeric: true }))
    .map((child) => ({ ...child, children: sorted(child) }));
  return sorted(root);
}
