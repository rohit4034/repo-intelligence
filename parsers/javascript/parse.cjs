// Trusted parser: creates syntax trees only; never imports repository modules.
const fs = require('node:fs');
const ts = require('typescript');
const inputs = JSON.parse(fs.readFileSync(0, 'utf8'));
const output = [];
for (const input of inputs) {
  const text = fs.readFileSync(input.absolute, 'utf8');
  const kind = /\.tsx$/.test(input.path) ? ts.ScriptKind.TSX : /\.jsx$/.test(input.path) ? ts.ScriptKind.JSX : /\.(ts|mts|cts)$/.test(input.path) ? ts.ScriptKind.TS : ts.ScriptKind.JS;
  const source = ts.createSourceFile(input.path, text, ts.ScriptTarget.Latest, true, kind);
  const line = node => source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1;
  const endLine = node => source.getLineAndCharacterOfPosition(node.end).line + 1;
  const result = {path:input.path, language: kind === ts.ScriptKind.TS || kind === ts.ScriptKind.TSX ? 'typescript' : 'javascript', lines:text.split('\n').length, size:Buffer.byteLength(text), imports:[], bindings:[], classes:[], functions:[], references:[], calls:[], warnings:[]};
  if (source.parseDiagnostics.length) {
    result.warnings = source.parseDiagnostics.map(item => `${input.path}:${source.getLineAndCharacterOfPosition(item.start || 0).line+1}: ${ts.flattenDiagnosticMessageText(item.messageText,' ')}`);
    output.push(result); continue;
  }
  const hasExport = node => node.modifiers?.some(mod => mod.kind === ts.SyntaxKind.ExportKeyword || mod.kind === ts.SyntaxKind.DefaultKeyword);
  const expressionName = node => {
    if (!node) return '';
    if (ts.isIdentifier(node)) return node.text;
    if (ts.isPropertyAccessExpression(node)) return expressionName(node.expression)+'.'+node.name.text;
    if (ts.isElementAccessExpression(node) && ts.isStringLiteral(node.argumentExpression)) return expressionName(node.expression)+'.'+node.argumentExpression.text;
    if (node.kind === ts.SyntaxKind.ThisKeyword) return 'this';
    return '';
  };
  const bindings = [];
  function binding(local,module,exported,node) { result.bindings.push({local,module,exported,line:line(node)}); bindings.push(local); }
  function visit(node, owner=null, className=null, exported=false) {
    exported = exported || !!hasExport(node);
    if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
      const module = node.moduleSpecifier.text;
      result.imports.push(module);
      const clause=node.importClause;
      if(clause?.name) binding(clause.name.text,module,'default',node);
      if(clause?.namedBindings) {
        if(ts.isNamespaceImport(clause.namedBindings)) binding(clause.namedBindings.name.text,module,'*',node);
        else for(const element of clause.namedBindings.elements) binding(element.name.text,module,element.propertyName?.text || element.name.text,node);
      }
    }
    if(ts.isExportDeclaration(node) && node.moduleSpecifier && ts.isStringLiteral(node.moduleSpecifier)) result.imports.push(node.moduleSpecifier.text);
    if(ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text==='require' && node.arguments.length && ts.isStringLiteral(node.arguments[0])) {
      const module=node.arguments[0].text;result.imports.push(module);
      if(ts.isVariableDeclaration(node.parent) && ts.isIdentifier(node.parent.name)) binding(node.parent.name.text,module,'*',node);
    }
    if(ts.isClassDeclaration(node) || ts.isClassExpression(node)) {
      const name=node.name?.text || (ts.isVariableDeclaration(node.parent) ? node.parent.name.getText(source) : 'default');
      result.classes.push({name,line_start:line(node),line_end:endLine(node)});
      ts.forEachChild(node,child=>visit(child,owner,name,exported));return;
    }
    const isFunction=ts.isFunctionDeclaration(node)||ts.isFunctionExpression(node)||ts.isArrowFunction(node)||ts.isMethodDeclaration(node)||ts.isConstructorDeclaration(node)||ts.isGetAccessor(node)||ts.isSetAccessor(node);
    if(isFunction && node.body) {
      let name=node.name?.getText(source);
      if(!name && ts.isVariableDeclaration(node.parent)) name=node.parent.name.getText(source);
      if(!name && ts.isPropertyAssignment(node.parent)) name=node.parent.name.getText(source);
      if(!name && ts.isBinaryExpression(node.parent)) name=expressionName(node.parent.left);
      if(!name && ts.isExportAssignment(node.parent)) name='default';
      if(ts.isConstructorDeclaration(node)) name='constructor';
      // Inline callbacks retain source coordinates and owner for traceability.
      name=name || `callback@${line(node)}:${source.getLineAndCharacterOfPosition(node.pos).character}`;
      const qualified_name=[className || (owner ? owner.qualified_name : null),name].filter(Boolean).join('.');
      const record={name,qualified_name,kind:className && !owner ? 'method':'function',file_path:input.path,line_start:line(node),line_end:endLine(node),parameters:node.parameters.map(item=>item.name.getText(source)),decorators:[],calls:[],references:[],is_entrypoint:exported || /^[A-Z]/.test(name) || ['main','handler'].includes(name),code:node.getText(source),exported};
      record.id=`${record.kind}:${input.path}:${qualified_name}:${node.getStart(source)}`;
      result.functions.push(record);
      visit(node.body,record,className,false);return;
    }
    if(owner && (ts.isCallExpression(node)||ts.isNewExpression(node))) {
      const name=expressionName(node.expression);
      if(name) result.calls.push({caller_id:owner.id,name,line:line(node)});
    }
    if(owner && ts.isIdentifier(node)) {
      // References include callback arguments and JSX components, without executing them.
      if(!(ts.isPropertyAccessExpression(node.parent) && node.parent.name===node)) result.references.push({caller_id:owner.id,name:node.text,line:line(node)});
    }
    ts.forEachChild(node,child=>visit(child,owner,className,exported));
  }
  visit(source);
  result.imports=[...new Set(result.imports)];
  output.push(result);
}
process.stdout.write(JSON.stringify(output));
