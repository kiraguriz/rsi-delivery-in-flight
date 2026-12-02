"""Small, explicit JSON interface subset, also copied into guest execution."""
import math

TYPES = {'object', 'array', 'string', 'integer', 'number', 'boolean', 'null'}

def check_schema(schema):
    if not isinstance(schema, dict) or schema.get('type') not in TYPES:
        raise ValueError('Each schema needs one supported type')
    allowed = {'type', 'description', 'enum'}
    if schema['type'] == 'object':
        allowed |= {'properties', 'required', 'additionalProperties'}
        properties = schema.get('properties', {})
        if not isinstance(properties, dict): raise ValueError('properties must be an object')
        for key, value in properties.items():
            if not isinstance(key, str): raise ValueError('Property name must be text')
            check_schema(value)
        required = schema.get('required', [])
        if not isinstance(required, list) or any(x not in properties for x in required):
            raise ValueError('required must name declared properties')
        if type(schema.get('additionalProperties', False)) is not bool:
            raise ValueError('additionalProperties must be boolean')
    if schema['type'] == 'array':
        allowed.add('items'); check_schema(schema.get('items'))
    if set(schema) - allowed: raise ValueError('Unsupported schema keywords')
    if 'enum' in schema and (not isinstance(schema['enum'], list) or not schema['enum']):
        raise ValueError('enum must be a nonempty list')

def validate(value, schema):
    kind = schema['type']
    good = {'object': isinstance(value, dict), 'array': isinstance(value, list),
            'string': isinstance(value, str), 'integer': type(value) is int,
            'number': type(value) is int or (type(value) is float and math.isfinite(value)),
            'boolean': type(value) is bool, 'null': value is None}[kind]
    if not good: raise ValueError('Value does not match interface type ' + kind)
    if 'enum' in schema and value not in schema['enum']: raise ValueError('Value outside enum')
    if kind == 'object':
        props = schema.get('properties', {})
        if any(k not in value for k in schema.get('required', [])): raise ValueError('Required input missing')
        if not schema.get('additionalProperties', False) and set(value) - set(props):
            raise ValueError('Undeclared object property')
        for k, v in value.items():
            if k in props: validate(v, props[k])
    if kind == 'array':
        for v in value: validate(v, schema['items'])

def equal(actual, expected, *, atol=0, rtol=0):
    # Approximation applies only to finite numerical leaves, never bools or
    # missing keys. A fixture cannot turn an arbitrary result into a PASS.
    for value in (atol, rtol):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError('Tolerance must be finite and nonnegative')
    if type(actual) in (int, float) and type(expected) in (int, float):
        if not math.isfinite(actual) or not math.isfinite(expected): return False
        return abs(actual-expected) <= atol + rtol*abs(expected)
    if type(actual) is not type(expected): return False
    if isinstance(actual, dict):
        return actual.keys()==expected.keys() and all(equal(actual[k],expected[k],atol=atol,rtol=rtol) for k in actual)
    if isinstance(actual, list):
        return len(actual)==len(expected) and all(equal(a,b,atol=atol,rtol=rtol) for a,b in zip(actual,expected))
    return actual == expected
