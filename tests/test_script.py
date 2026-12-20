"""Pure script contracts; no controller, capture, transport or OCR is used."""

from dataclasses import FrozenInstanceError, replace
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_kit import script as S  # noqa: E402


def validated(text, **options):
    program = S.expand(S.parse(text), {}.__getitem__, options.pop("params", {}))
    S.prevalidate(program, layout=options.pop("layout", "us"),
                  target_os=options.pop("target_os", "windows"),
                  raw_points=options.pop("raw_points", False),
                  profile_lock=options.pop("profile_lock", False))
    assert not options
    return program


@pytest.mark.parametrize("text,cls", [
    ("kEy ctrl+c ctrl+v x2", S.Key),
    ("HOLD alt", S.Hold), ("RELEASE", S.Release),
    ("RELEASE ctrl+shift", S.Release),
    ("TYPE hello", S.Type), ("STRING hello", S.Type),
    ("TYPELN hello", S.Type), ("STRINGLN hello", S.Type),
    ("WAIT 0", S.Wait), ("DELAY 30000", S.Wait),
    ('CLICK "Open|Ouvrir" #2 IN topleft', S.Pointer),
    ('DCLICK "File"', S.Pointer), ('RCLICK "File"', S.Pointer),
    ('MCLICK "File"', S.Pointer), ('MOVE HERE', S.Pointer),
    ('DRAG "File" TO "Folder" IN bottomright', S.Pointer),
    ('SCROLL down 50 AT "List"', S.Scroll), ("SCROLL UP 1", S.Scroll),
    ('EXPECT NOT "Error|Erreur" IN top WITHIN 60000 ELSE CONTINUE', S.Expect),
    ("EXPECT CHANGE", S.Expect), ("EXPECT STABLE", S.Expect),
    ("READ AS result", S.Read), ("READ IN 0,0,1,1 AS result_2", S.Read),
    ("PROFILE robotic", S.Profile), ("REQUIRE os windows|linux", S.Require),
    ("REQUIRE layout us|fr", S.Require),
    ("GUI r", S.Key), ("CTRL ALT DELETE", S.Key),
    ("ENTER", S.Key), ("ALT F4", S.Key),
])
def test_grammar_accepts(text, cls):
    program = validated(text)
    assert len(program.statements) == 1
    assert isinstance(program.statements[0], cls)
    assert program.statements[0].line == 1


def test_verbatim_text_and_aliases_and_source_lines():
    program = S.parse('# comment\nREM comment\n\n  tYpE   a # REM "b"  \nSTRINGLN z')
    assert program.statements == (S.Type(line=4, text='  a # REM "b"  '),
                                  S.Type(line=5, text="z", newline=True))
    with pytest.raises(FrozenInstanceError):
        program.statements[0].text = "changed"
    with pytest.raises(FrozenInstanceError):
        program.statements = ()


def test_quoted_escapes_alternatives_and_defaults():
    statement = validated(r'EXPECT "A\"B|C\\D|E\|F"').statements[0]
    assert statement.condition.patterns == ('A"B', 'C\\D', 'E|F')
    assert statement.within == 3000
    assert statement.on_failure == "stop"
    target = validated('CLICK "Open" #2 IN center').statements[0].target
    assert target.nth == 2
    assert target.region == "center"
    assert validated("KEY enter tab x50").statements[0].repeat == 50
    assert validated("GUI r").statements[0].combos == ("gui+r",)


@pytest.mark.parametrize("text,code", [
    ("NONSENSE yes", "unknown_verb"), ("TYPE", "syntax"),
    ("TYPE ", "syntax"), ("TYPE\tvalue", "syntax"),
    ("WAIT -1", "invalid_number"), ("WAIT 30001", "invalid_number"),
    ("WAIT 1.5", "invalid_number"), ("WAIT 1 more", "syntax"),
    ("KEY", "syntax"), ("KEY enter x0", "invalid_number"),
    ("KEY enter x51", "invalid_number"), ("KEY x2 enter", "syntax"),
    ("KEY enter x2 x3", "syntax"), ("HOLD ctrl alt", "syntax"),
    ("RELEASE alt extra", "syntax"), ("ENTER x2", "invalid_key"),
    ("PROFILE fast", "invalid_profile"), ("PROFILE normal extra", "syntax"),
    ("REQUIRE os solaris", "invalid_requirement"),
    ("REQUIRE layout de", "invalid_requirement"),
    ("REQUIRE layout us fr", "syntax"),
    ('CLICK ""', "syntax"), ('CLICK "Open|"', "syntax"),
    ('CLICK "Open" trailing', "syntax"), ('CLICK "Open"#2', "syntax"),
    ('CLICK "Open" #0', "invalid_number"),
    ('CLICK "Open" IN elsewhere', "invalid_region"),
    ('CLICK "bad\\q"', "syntax"), ('CLICK "unterminated', "syntax"),
    ('DRAG "A" "B"', "syntax"), ("DRAG HERE TO HERE TO HERE", "syntax"),
    ("MOVE @nan,0", "invalid_number"), ("MOVE @1.1,0", "invalid_number"),
    ("MOVE @0,1,2", "syntax"),
    ("SCROLL sideways 1", "syntax"), ("SCROLL up 0", "invalid_number"),
    ("SCROLL down 51", "invalid_number"), ("SCROLL up 2 HERE", "syntax"),
    ('EXPECT "Open" WITHIN 60001', "invalid_number"),
    ('EXPECT "Open" ELSE RETRY', "syntax"),
    ('EXPECT "Open" ELSE STOP WITHIN 1', "syntax"),
    ("EXPECT CHANGE IN nowhere", "invalid_region"), ("EXPECT NOT CHANGE", "syntax"),
    ("READ", "syntax"), ("READ AS bad-name", "syntax"),
    ("READ IN 0.8,0,0.3,1 AS out", "invalid_region"),
    ("READ IN 0,0,0,1 AS out", "invalid_region"),
    ("CALL ../bad", "invalid_workflow_name"),
    ("CALL good param", "syntax"), ("CALL good x=1 x=2", "syntax"),
    ("CALL good x=", "syntax"),
])
def test_rejected_grammar_has_stable_error_and_source_line(text, code):
    with pytest.raises(S.ScriptError) as caught:
        validated("# comment\n" + text)
    assert caught.value.code == code
    assert caught.value.line == 2
    assert "line 2" in str(caught.value)


@pytest.mark.parametrize("text,options,code", [
    ("KEY ctrl+bogus", {}, "invalid_key"),
    ("HOLD a+b+c+d+e+f+g", {}, "invalid_key"),
    ("RELEASE missing", {}, "invalid_key"),
    ("TYPE ok✓", {}, "unsupported_text"),
    ("TYPELN é", {}, "unsupported_text"),
    ("TYPE é", {"layout": "fr"}, None),
    ("TYPE a", {"layout": "de"}, "invalid_layout"),
    ("REQUIRE os linux", {}, "requirement_failed"),
    ("REQUIRE layout fr", {}, "requirement_failed"),
    ("REQUIRE os windows|linux", {}, None),
    ("PROFILE human", {"profile_lock": True}, "profile_locked"),
    ("MOVE @0,1", {}, "raw_points_disabled"),
    ("MOVE @0,1", {"raw_points": True}, None),
    ("DRAG HERE TO @0.5,0.5", {}, "raw_points_disabled"),
    ("SCROLL down 1 AT @0,0", {}, "raw_points_disabled"),
])
def test_prevalidation_checks_all_statement_types(text, options, code):
    if code is None:
        validated(text, **options)
    else:
        with pytest.raises(S.ScriptError) as caught:
            validated(text, **options)
        assert caught.value.code == code


def test_prevalidation_visits_the_entire_program(monkeypatch):
    from kvm import keys
    combos, texts = [], []
    original_combo, original_text = keys.parse_combo, keys.text_to_steps

    def combo(value):
        combos.append(value)
        return original_combo(value)

    def text(value, layout):
        texts.append(value)
        return original_text(value, layout)

    monkeypatch.setattr(keys, "parse_combo", combo)
    monkeypatch.setattr(keys, "text_to_steps", text)
    validated("KEY enter tab\nHOLD ctrl\nRELEASE ctrl\nTYPE a\nTYPELN b")
    assert combos == ["enter", "tab", "ctrl", "ctrl"]
    assert texts == ["a", "b\n"]


def test_substitution_is_literal_and_only_on_text():
    value = '"\nKEY enter\nPROFILE human|other {nested}'
    program = validated('TYPE {value}\nCLICK "{value}"\nEXPECT "{value}"',
                        params={"value": value})
    assert len(program.statements) == 3
    assert program.statements[0].text == value
    assert program.statements[1].target.patterns == (value,)
    assert program.statements[2].condition.patterns == (value,)
    assert validated("TYPE {{value}}").statements[0].text == "{value}"


def test_call_parameters_parse_before_substitution_and_preserve_source_lines():
    library = {"inner": S.parse("# header\nTYPE {message}\nEXPECT \"{label}\"")}
    program = S.expand(S.parse('CALL inner message="{input}" label="A\\|B"'),
                       library.__getitem__, {"input": 'hi\nKEY enter "x"'})
    assert program.statements[0] == S.Type(line=2, text='hi\nKEY enter "x"')
    assert program.statements[1].condition.patterns == ("A|B",)
    assert program.expanded
    S.prevalidate(program, layout="us", target_os="windows", raw_points=False,
                  profile_lock=False)


@pytest.mark.parametrize("text,params,code", [
    ("TYPE {missing}", {}, "missing_parameter"),
    ("TYPE {missing", {}, "invalid_parameter"),
    ("TYPE }", {}, "invalid_parameter"),
    ("TYPE {value}", {"value": 123}, "invalid_parameter"),
    ("TYPE {value}", {"value": ""}, "syntax"),
    ("TYPE {{secret:password}}", {}, "secret_refused"),
    ('EXPECT "{{secret:password}}"', {}, "secret_refused"),
    ("TYPE {value}", {"value": "{{secret:password}}"}, "secret_refused"),
    ("TYPE {value}", {"value": "x" * 2001}, "line_too_long"),
])
def test_substitution_errors(text, params, code):
    with pytest.raises(S.ScriptError) as caught:
        validated(text, params=params)
    assert caught.value.code == code
    assert caught.value.line == 1


def test_depth_cycle_statement_and_line_limits():
    library = {"a": S.parse("CALL b"), "b": S.parse("CALL c"),
               "c": S.parse("CALL d"), "d": S.parse("KEY enter")}
    assert len(S.expand(S.parse("CALL a"), library.__getitem__, {}).statements) == 1
    library["d"] = S.parse("CALL e")
    library["e"] = S.parse("KEY enter")
    with pytest.raises(S.ScriptError, match="call_depth"):
        S.expand(S.parse("CALL a"), library.__getitem__, {})
    library["b"] = S.parse("CALL a")
    with pytest.raises(S.ScriptError, match="call_cycle"):
        S.expand(S.parse("CALL a"), library.__getitem__, {})
    chunk = S.parse("KEY enter\n" * 200)
    assert len(S.expand(S.parse("CALL chunk\nCALL chunk"), lambda _: chunk, {}).statements) == 400
    with pytest.raises(S.ScriptError, match="statement_limit"):
        S.expand(S.parse("CALL chunk\nCALL chunk\nKEY tab"), lambda _: chunk, {})
    assert len(validated("KEY enter\n" * 400).statements) == 400
    with pytest.raises(S.ScriptError, match="statement_limit"):
        validated("KEY enter\n" * 401)
    assert validated("TYPE " + "a" * 1995)
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.parse("TYPE " + "a" * 1996)


def test_statement_limit_applies_after_call_expansion():
    program = S.parse("CALL empty\n" * 401)
    assert S.expand(program, lambda _: S.parse("# empty workflow"), {}).statements == ()


def test_calls_must_be_expanded_and_loader_errors_are_script_errors():
    with pytest.raises(S.ScriptError, match="unexpanded_call"):
        S.prevalidate(S.parse("CALL missing"), layout="us", target_os="windows",
                      raw_points=False, profile_lock=False)
    with pytest.raises(S.ScriptError) as caught:
        S.expand(S.parse("\nCALL missing"), {}.__getitem__, {})
    assert (caught.value.code, caught.value.line) == ("unknown_workflow", 2)


def test_canonical_json_and_sha256_bind_expanded_semantics():
    first = validated('KEY enter\nTYPE literal\nEXPECT "OK"')
    second = validated('# comment\nENTER\nSTRING literal\nEXPECT "OK" WITHIN 3000 ELSE STOP')
    serialized = S.canonical(first)
    assert json.loads(serialized)["version"] == 1
    assert serialized == S.canonical(second)
    assert S.sha256(first) == hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    assert S.sha256(first) != S.sha256(validated('KEY enter\nTYPE changed\nEXPECT "OK"'))
    assert S.sha256(first) != S.sha256(validated('KEY enter\nTYPE literal \nEXPECT "OK"'))
    with pytest.raises(S.ScriptError, match="unexpanded_program"):
        S.canonical(S.parse("CALL unfinished"))


@pytest.mark.parametrize("text", [
    'CLICK SEE "button" IN top', 'DCLICK SEE "button"',
    'RCLICK SEE "button"', 'MCLICK SEE "button"', 'MOVE SEE "button"',
    'DRAG SEE "source" IN left TO SEE "destination" IN right',
    'SCROLL down 1 AT SEE "list" IN center',
    'EXPECT SEE "a dialog is open" IN top WITHIN 10 ELSE CONTINUE',
])
def test_see_grammar_and_prevalidation_opt_in(text):
    program = S.expand(S.parse(text), {}.__getitem__, {})
    with pytest.raises(S.ScriptError) as caught:
        S.prevalidate(program, layout="us", target_os="windows",
                      raw_points=False, profile_lock=False)
    assert caught.value.code == "vision_unavailable" and caught.value.line == 1
    S.prevalidate(program, layout="us", target_os="windows", raw_points=False,
                  profile_lock=False, vision_available=True)
    statement = program.statements[0]
    value = statement.condition if isinstance(statement, S.Expect) else statement.target
    assert value.kind == "see" and len(value.patterns) == 1
    assert '"kind":"see"' in S.canonical(program)
    assert S.sha256(program) != S.sha256(S.expand(S.parse(text.replace("SEE ", "")),
                                                {}.__getitem__, {}))


@pytest.mark.parametrize("text", ['EXPECT SEE "A|B"', 'CLICK SEE "A|B"',
                                  'CLICK SEE "button" #2', 'EXPECT SEE ""'])
def test_see_rejects_alternatives_nth_and_empty_text(text):
    with pytest.raises(S.ScriptError, match="syntax") as caught:
        S.parse(text)
    if "|" in text:
        assert "alternatives" in str(caught.value)


@pytest.mark.parametrize("text", ['EXPECT SEE "{{secret:fake}}"',
                                  'CLICK SEE "{{secret:fake}}"'])
def test_see_reuses_secret_and_length_limits(text):
    with pytest.raises(S.ScriptError, match="secret_refused"):
        S.parse(text)
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.parse('CLICK SEE "' + 'a' * 2000 + '"')


def test_see_substitution_is_one_literal_and_refuses_secret():
    program = S.expand(S.parse('CLICK SEE "{label}"'), {}.__getitem__,
                       {"label": "A|B"})
    assert program.statements[0].target.patterns == ("A|B",)
    with pytest.raises(S.ScriptError, match="secret_refused"):
        S.expand(S.parse('EXPECT SEE "{label}"'), {}.__getitem__,
                 {"label": "{{secret:fake}}"})


def test_old_canonical_output_is_byte_identical():
    program = validated('KEY enter\nCLICK "Ready" IN top\nEXPECT "OK"')
    expected = ('{"statements":[{"combos":["enter"],"op":"key","repeat":1},'
                '{"end":null,"op":"pointer","target":{"kind":"text","nth":null,'
                '"patterns":["Ready"],"point":null,"region":"top"},"verb":"click"},'
                '{"condition":{"kind":"text","patterns":["OK"],"region":null},'
                '"on_failure":"stop","op":"expect","within":3000}],"version":1}')
    assert S.canonical(program).encode("utf-8") == expected.encode("utf-8")


def test_single_quotes_inside_see_description_survive_parse_expand_and_canonical():
    description = "the 'Créer' button"
    program = S.expand(S.parse('CLICK SEE "' + description + '"'), {}.__getitem__, {})
    assert program.statements[0].target.patterns == (description,)
    S.prevalidate(program, layout="us", target_os="windows", raw_points=False,
                  profile_lock=False, vision_available=True)
    import json
    assert json.loads(S.canonical(program))["statements"][0]["target"]["patterns"] == [description]


def test_receipt_binds_scoped_literals_and_context_into_approval():
    text = 'EXPECT RECEIPT "{receipt}" IN bottom AT "{folder}" IN 0,0,1,0.4 WITHIN 75 ELSE CONTINUE'
    params = {"receipt": 'Revision 3|4 "{untouched}"', "folder": "Inbox|Archive"}
    program = validated(text, params=params)
    check = program.statements[0]
    assert check.within == 75 and check.on_failure == "continue"
    assert json.loads(S.canonical(program))["statements"][0]["condition"] == {
        "kind": "receipt", "patterns": [params["receipt"]], "region": "bottom",
        "context": params["folder"], "context_region": [0.0, 0.0, 1.0, 0.4],
    }
    assert S.sha256(program) != S.sha256(validated(text, params={**params, "folder": "Outbox"}))
    assert S.sha256(program) != S.sha256(validated(text.replace("0,0,1,0.4", "top"), params=params))


@pytest.mark.parametrize("body", [
    '"" IN bottom AT "folder" IN top', '"id" IN bottom AT " " IN top',
    '"x|y" IN bottom AT "folder" IN top', '"id" IN bottom AT "x|y" IN top',
    '"id" AT "folder" IN top', '"id" IN bottom AT "folder"',
    '"id" IN bottom AT folder IN top', '"id" IN nowhere AT "folder" IN top',
    '"id" IN bottom AT "folder" IN nowhere',
])
def test_receipt_requires_one_scoped_literal_per_role(body):
    with pytest.raises(S.ScriptError):
        S.parse("EXPECT RECEIPT " + body)


@pytest.mark.parametrize("field", ["receipt", "folder"])
@pytest.mark.parametrize("value,code", [
    (" ", "syntax"), ("{{secret:fake}}", "secret_refused"), ("x" * (S.MAX_LINE + 1), "line_too_long"),
])
def test_receipt_expansion_rejects_invalid_literals(field, value, code):
    text = 'EXPECT RECEIPT "{receipt}" IN bottom AT "{folder}" IN top'
    params = {"receipt": "Revision 3", "folder": "Documents", field: value}
    with pytest.raises(S.ScriptError) as error:
        validated(text, params=params)
    assert error.value.code == code


def test_receipt_context_must_remain_distinct_after_expansion():
    with pytest.raises(S.ScriptError, match="syntax"):
        validated('EXPECT RECEIPT "{result}" IN top AT "{folder}" IN bottom',
                  params={"result": "Same label", "folder": "Same label"})


@pytest.mark.parametrize("change,code", [
    ({"region": None}, "invalid_region"), ({"context_region": None}, "invalid_region"),
    ({"context_region": (0, 0, 0, 0)}, "invalid_region"),
    ({"patterns": ("one", "two")}, "syntax"), ({"patterns": ()}, "syntax"),
    ({"context": "  "}, "syntax"), ({"context": "{{secret:fake}}"}, "secret_refused"),
    ({"context": "x" * (S.MAX_LINE + 1)}, "line_too_long"),
])
def test_prevalidate_checks_preconstructed_receipt(change, code):
    parsed = validated('EXPECT RECEIPT "R2" IN bottom AT "folder" IN top')
    check, = parsed.statements
    program = S.Program((replace(check, condition=replace(check.condition, **change)),), expanded=True)
    with pytest.raises(S.ScriptError) as error:
        S.prevalidate(program, layout="us", target_os="windows", raw_points=False, profile_lock=False)
    assert error.value.code == code


@pytest.mark.parametrize("field", ["receipt", "context"])
def test_receipt_identity_must_fit_untruncated_ocr_lines(field):
    from agent_kit.perception import MAX_TEXT_CHARS

    template = 'EXPECT RECEIPT "{receipt}" IN bottom AT "{context}" IN top'
    params = {"receipt": "Saved", "context": "Folder", field: "A" * (MAX_TEXT_CHARS - 1)}
    usable = validated(template, params=params)
    S.parse(template.format(**params))
    params[field] += "A"
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.parse(template.format(**params))
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.expand(S.parse(template), {}.__getitem__, params)
    check, = usable.statements
    change = {"patterns": (params[field],)} if field == "receipt" else {"context": params[field]}
    condition = replace(check.condition, **change)
    program = S.Program((replace(check, condition=condition),), expanded=True)
    with pytest.raises(S.ScriptError, match="line_too_long"):
        S.prevalidate(program, layout="us", target_os="windows", raw_points=False, profile_lock=False)
