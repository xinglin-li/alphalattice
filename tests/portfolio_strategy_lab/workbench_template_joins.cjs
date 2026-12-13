// The Workbench composes a fragment (html`...`) only as a template. A fragment joined by + or +=, put in a plain
// template literal, or turned into a string by String(), .toString(), .concat() or .join() becomes text, which the
// next template escapes, so its tags print (Team > Sessions once read `<p class="note-line">`). This guard reads
// the whole app source as the build bundles it, resolves each call to the function it names (a module's member
// through its returned object), and refuses every such site by file and line. A fragment read as data goes through
// html.js's markupOf, isBlank or textOf; a sentence with a fragment in a slot through t(), which keeps it whole.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {babelParse,traverse}=require('../../third_party/playwright/node_modules/playwright/lib/transform/babelBundle.js');
const finish=require('./workbench_library.cjs').guard('workbench_template_joins');

// The sites that join a fragment as text, in one program (`files`: [line its file starts at, its name]).
function joins(text,files=[[1,'source']]) {
  const ast=babelParse(text,'workbench.js',false),returns=new Map(),found=[];
  const where=(line)=>{const [start,name]=files.filter(([first])=>first<=line).at(-1);return `${name}:${line-start+1}`;};
  // the function a callee names: a declared function, a constant arrow, or a module's returned member
  function named(callee) {
    if(callee.isIdentifier()) {
      const binding=callee.scope.getBinding(callee.node.name);if(!binding)return null;
      if(binding.path.isFunctionDeclaration())return binding.path;
      const init=binding.path.isVariableDeclarator()&&!binding.constantViolations.length ? binding.path.get('init') : null;
      return init?.isFunction() ? init : null;
    }
    if(!callee.isMemberExpression()||callee.node.computed||!callee.get('object').isIdentifier())return null;
    const binding=callee.scope.getBinding(callee.node.object.name);
    if(!binding?.path.isVariableDeclarator())return null;
    let module=binding.path.get('init');
    if(module.isCallExpression())module=module.get('callee');
    if(module.isParenthesizedExpression())module=module.get('expression');
    if(!module.isFunction())return null;
    let member=null;
    module.traverse({Function(inner){inner.skip();},ReturnStatement(ret){
      const object=ret.get('argument');if(!object.isObjectExpression())return;
      for(const property of object.get('properties')) {
        if((property.node.key?.name??property.node.key?.value)!==callee.node.property.name)continue;
        if(property.isObjectMethod())member=property;
        else if(property.isObjectProperty()){const value=property.get('value');member=value.isFunction() ? value : value.isIdentifier() ? named(value) : null;}
      }
    }});
    return member;
  }
  function yieldsFragment(fn) {
    if(returns.has(fn.node))return returns.get(fn.node);
    returns.set(fn.node,false); // a recursion reads as text until a return says otherwise
    let fragment=false;
    if(fn.isArrowFunctionExpression()&&!fn.get('body').isBlockStatement())fragment=isFragment(fn.get('body'));
    else fn.traverse({Function(inner){inner.skip();},ReturnStatement(ret){if(ret.node.argument&&isFragment(ret.get('argument')))fragment=true;}});
    returns.set(fn.node,fragment);
    return fragment;
  }
  // an expression that may hold a fragment
  function isFragment(expression,seen=new Set()) {
    if(!expression?.node)return false;
    if(expression.isTaggedTemplateExpression())return expression.get('tag').isIdentifier({name:'html'});
    if(expression.isCallExpression()) {
      const callee=expression.get('callee');
      if(callee.isIdentifier({name:'raw'}))return true;
      const fn=named(callee);return fn ? yieldsFragment(fn) : false;
    }
    if(expression.isConditionalExpression())return isFragment(expression.get('consequent'),seen)||isFragment(expression.get('alternate'),seen);
    if(expression.isLogicalExpression())return isFragment(expression.get('left'),seen)||isFragment(expression.get('right'),seen);
    if(expression.isParenthesizedExpression())return isFragment(expression.get('expression'),seen);
    if(expression.isSequenceExpression())return isFragment(expression.get('expressions').at(-1),seen);
    if(expression.isIdentifier()) {
      const binding=expression.scope.getBinding(expression.node.name);
      if(!binding||seen.has(binding)||!binding.path.isVariableDeclarator())return false;
      seen.add(binding);
      return isFragment(binding.path.get('init'),seen)||binding.constantViolations.some((write)=>write.isAssignmentExpression()&&isFragment(write.get('right'),seen));
    }
    return false;
  }
  // an array of fragments: a literal holding one, or a map whose callback yields one
  function fragments(expression) {
    if(expression.isArrayExpression())return expression.get('elements').some((item)=>item.node&&isFragment(item));
    if(expression.isCallExpression()&&expression.get('callee').isMemberExpression()) {
      const callee=expression.get('callee'),method=callee.node.property.name;
      if(['map','flatMap'].includes(method)){const callback=expression.get('arguments.0'),fn=callback?.isFunction() ? callback : callback?.node ? named(callback) : null;return Boolean(fn&&yieldsFragment(fn));}
      if(method==='concat')return fragments(callee.get('object'))||expression.get('arguments').some((item)=>isFragment(item)||fragments(item));
      if(['filter','slice','reverse','sort'].includes(method))return fragments(callee.get('object'));
    }
    if(expression.isIdentifier()) {
      const binding=expression.scope.getBinding(expression.node.name),init=binding?.path.isVariableDeclarator() ? binding.path.get('init') : null;
      return Boolean(init?.node&&fragments(init));
    }
    return false;
  }
  // an expression that is an array: a literal, an array-only method's result, a shared method's (slice, concat)
  // result on an array, or a name bound to one; a string's slice or concat is a string
  function arrayLike(expression) {
    if(expression.isArrayExpression())return true;
    if(expression.isCallExpression()&&expression.get('callee').isMemberExpression()&&!expression.get('callee').node.computed) {
      const callee=expression.get('callee'),method=callee.node.property.name;
      if(['slice','concat'].includes(method))return arrayLike(callee.get('object'));
      return ['map','flatMap','filter','reverse','sort','flat'].includes(method);
    }
    if(expression.isIdentifier()){const binding=expression.scope.getBinding(expression.node.name),init=binding?.path.isVariableDeclarator() ? binding.path.get('init') : null;return Boolean(init?.node&&arrayLike(init));}
    return false;
  }
  const refuse=(site,form)=>found.push(`${where(site.node.loc.start.line)} ${form}`);
  traverse(ast,{
    BinaryExpression(site){if(site.node.operator==='+'&&(isFragment(site.get('left'))||isFragment(site.get('right'))))refuse(site,'joins a fragment with +');},
    AssignmentExpression(site){if(site.node.operator==='+='&&(isFragment(site.get('left'))||isFragment(site.get('right'))))refuse(site,'joins a fragment with +=');},
    TemplateLiteral(site){if(!site.parentPath.isTaggedTemplateExpression()&&site.get('expressions').some((part)=>isFragment(part)))refuse(site,'puts a fragment in a plain template literal');},
    CallExpression(site) {
      const callee=site.get('callee');
      if(callee.isIdentifier({name:'String'})&&site.node.arguments.length&&isFragment(site.get('arguments.0')))refuse(site,'turns a fragment into a string with String()');
      if(!callee.isMemberExpression()||callee.node.computed)return;
      const method=callee.node.property.name;
      if(['toString','concat'].includes(method)&&isFragment(callee.get('object')))refuse(site,`turns a fragment into a string with .${method}()`);
      // a fragment handed to a string's concat becomes text; an array's concat keeps it an item
      else if(method==='concat'&&!arrayLike(callee.get('object'))&&site.get('arguments').some((item)=>isFragment(item)))refuse(site,'turns a fragment into a string with .concat()');
      if(method==='join'&&fragments(callee.get('object')))refuse(site,'joins fragments with .join()');
    },
  });
  return found;
}

// Each refused form is red, each composed form green (the guard's own table).
const HTML='const html=(s,...v)=>v; const raw=(m)=>m; const t=(k,v)=>k; const markupOf=(x)=>x; const isBlank=(x)=>!x; const textOf=(x)=>x; const joinMarkup=(l)=>l;\n';
const FORMS=[
  ['a + join',true,'const a=html`<p></p>`; const b=a+"x";'],
  ['a + join through a called function',true,'function note(){return html`<p></p>`;} const b=note()+note();'],
  ['a + join through a module member',true,'const Notes=(()=>{function note(){return html`<p></p>`;} return {note};})(); const b="x"+Notes.note();'],
  ['a + join through a held variable',true,'function note(){return html`<p></p>`;} const first=true ? note() : ""; const b=first+note();'],
  ['a += join',true,'let b=""; b+=html`<p></p>`;'],
  ['a plain template literal',true,'const a=html`<p></p>`; const b=`${a} more`;'],
  ['String()',true,'const a=html`<p></p>`; const b=String(a);'],
  ['.toString()',true,'const a=html`<p></p>`; const b=a.toString();'],
  ['.join() of a mapped list',true,'const b=[1,2].map((n)=>html`<li>${n}</li>`).join("");'],
  ['.join() of a literal list',true,'const b=[html`<p></p>`,"x"].join(" ");'],
  ['a fragment handed to a string\'s concat',true,'const a=html`<p></p>`; const b="x".concat(a);'],
  ['a fragment handed to a sliced string\'s concat',true,'const b="heading".slice(0).concat(html`<p></p>`);'],
  ['a fragment handed to a chained string concat',true,'const b="a".concat("b").concat(html`<p></p>`);'],
  ['.join() of a list mapped by a named function',true,'function note(n){return html`<li>${n}</li>`;} const b=[1,2].map(note).join("");'],
  ['.join() of a list mapped by a module member',true,'const Notes=(()=>{function note(n){return html`<li>${n}</li>`;} return {note};})(); const b=[1,2].map(Notes.note).join("");'],
  ['.join() of a list concatenated with a fragment',true,'const b=["x"].concat(html`<p></p>`).join("");'],
  ['composed as a template',false,'function note(){return html`<p></p>`;} const b=html`${note()}${note()}`;'],
  ['joined by joinMarkup',false,'const b=joinMarkup([html`<p></p>`,html`<p></p>`]);'],
  ['read through the owner',false,'const a=html`<p></p>`; const b=[markupOf(a),isBlank(a),textOf(a)];'],
  ['a slot of a sentence',false,'const b=t("{n} more",{n:html`<b>1</b>`});'],
  ['strings joined as strings',false,'const word=(c)=>c.toLowerCase(); const b=word("A")+" "+word("B"); const c=[word("A")].join(" ");'],
  ['a DOM write',false,'const a=html`<p></p>`; document.body.innerHTML=a;'],
  ['an array concatenated with a fragment, composed',false,'const b=html`${[html`<p></p>`].concat(html`<p></p>`)}`;'],
  ['an array literal\'s slice concatenated with a fragment',false,'const b=[html`<p></p>`].slice(0).concat(html`<p></p>`);'],
  ['a list mapped by a named word function',false,'const word=(c)=>c.toLowerCase(); const b=["A"].map(word).join(" ");'],
];
for(const [form,refused,source] of FORMS)assert.equal(joins(HTML+source).length>0,refused,`${form}: ${refused ? 'refused' : 'composed'}`);
assert.deepEqual(joins(HTML+'\nconst a=html`<p></p>`;\nconst b=a+"x";',[[1,'planted.js']]),['planted.js:4 joins a fragment with +'],'a site is named by its file and line');

// The Workbench's own source: the app as the build bundles it (its order, one program), then every other script.
const appDir=path.resolve(process.argv[2]),source=path.dirname(path.dirname(appDir));
const build=fs.readFileSync(path.join(__dirname,'../../scripts/build_local_web_ui.py'),'utf8');
const bundled=[...build.matchAll(/"js\/app\/([\w-]+\.js)"/g)].map((m)=>m[1]);
assert.ok(bundled.includes('html.js')&&bundled.includes('boot.js'),'the build names the app files');
let text='(function(){\n',line=2;const files=[];
for(const name of bundled){const body=fs.readFileSync(path.join(appDir,name),'utf8');files.push([line,'js/app/'+name]);text+=body+'\n';line+=body.split('\n').length;}
const found=joins(text+'})();',files);
for(const folder of ['js/app','js/engines','js/data'])for(const name of fs.readdirSync(path.join(source,folder)).filter((n)=>n.endsWith('.js'))) {
  if(folder==='js/app'&&bundled.includes(name))continue;
  if(folder==='js/data')continue; // the dictionary is data, not a template
  found.push(...joins(fs.readFileSync(path.join(source,folder,name),'utf8'),[[1,`${folder}/${name}`]]));
}
assert.deepEqual(found,[],'every fragment in the Workbench is composed as a template');
finish();
