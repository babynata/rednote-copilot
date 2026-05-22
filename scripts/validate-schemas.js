const fs = require('fs');
const path = require('path');

const schemas = [
  'tools/schemas/browser-action.json',
  'tools/schemas/session-state.json',
  'config/selectors.json'
];

let allValid = true;

for (const schemaPath of schemas) {
  try {
    const content = fs.readFileSync(schemaPath, 'utf8');
    JSON.parse(content);
    console.log(`✓ ${schemaPath}`);
  } catch (e) {
    console.error(`✗ ${schemaPath}: ${e.message}`);
    allValid = false;
  }
}

if (!allValid) process.exit(1);
console.log('All schemas valid.');