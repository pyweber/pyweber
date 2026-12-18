from pyweber.components.general import TextArea
from pyweber.components.input import InputText
from pyweber.core.template import Template
from pyweber.utils.language import configured_document_lang, normalize_lang


def test_normalize_lang():
    assert normalize_lang('pt_PT') == 'pt-PT'
    assert normalize_lang('EN') == 'en'
    assert normalize_lang('not a lang') == ''
    assert normalize_lang('') == ''


def test_template_applies_config_lang_when_missing(monkeypatch):
    monkeypatch.setenv('PYWEBER_LANG', 'pt-PT')
    template = Template(template='<html><head></head><body><input></body></html>', include_uuid=False)
    assert template.root.get_attr('lang') == 'pt-PT'


def test_template_keeps_explicit_page_lang(monkeypatch):
    monkeypatch.setenv('PYWEBER_LANG', 'pt-PT')
    template = Template(
        template='<html lang="en"><head></head><body></body></html>',
        include_uuid=False,
    )
    assert template.root.get_attr('lang') == 'en'


def test_configured_document_lang_from_env(monkeypatch):
    monkeypatch.setenv('PYWEBER_LANG', 'pt')
    assert configured_document_lang() == 'pt'


def test_input_and_textarea_lang_spellcheck():
    field = InputText(name='q', lang='pt', spellcheck=True)
    html = field.to_html()
    assert 'lang="pt"' in html
    assert 'spellcheck="true"' in html
    area = TextArea(name='bio', lang='pt', spellcheck=False)
    area_html = area.to_html()
    assert 'lang="pt"' in area_html
    assert 'spellcheck="false"' in area_html
