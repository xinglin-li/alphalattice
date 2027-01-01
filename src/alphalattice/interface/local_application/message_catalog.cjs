// The UI audit and isolated Node readers use the Python catalog owner's exact projection.
const path = require('node:path');
let forms;
module.exports = function messageWords(form = 'words') {
  if (!forms) {
    const root = path.resolve(__dirname, '../../../..');
    const python = path.join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
    const read = require('node:child_process').spawnSync(python,
      ['-B', '-c', 'import json; from alphalattice.interface.local_application.message_catalog import catalog_words, workbench_words; print(json.dumps(dict(words=workbench_words(), one=catalog_words("one"))))'],
      {cwd:root, encoding:'utf8', windowsHide:true,
       maxBuffer:2 ** 24, // the words passed Node's own bound, one MiB
       env:{...process.env, PYTHONPATH:path.join(root,'src'), ALPHALATTICE_NETWORK_DISABLED:'1'}});
    if (read.status !== 0) throw Error('message_catalog.projection_unreadable: ' + (read.stderr || read.error));
    forms = JSON.parse(read.stdout);
    for (const table of Object.values(forms)) Object.freeze(table);
  }
  return forms[form];
};
