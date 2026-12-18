import os
from uuid import uuid4
from pyweber.core.element import Element, SEARCH_MODE
from pyweber.config.config import config
from pyweber.utils.types import HTTPStatusCode, GetBy

class Template:
    def __init__(self, template: str, status_code: int = 200, title: str = None, include_uuid: bool = True, **kwargs):
        self.__include_uuid = include_uuid
        self.__template = Element.read_file(file_path=template)
        self.kwargs = kwargs
        self.data = None
        self.__status_code = status_code
        self.__icon: str = self.get_icon()
        self.title = title
        self.__root = self.parse_html()

    @property
    def include_uuid(self) -> bool:
        """When False, HTML is static (no uuid attrs) and the reactive WS script is not injected."""
        return self.__include_uuid

    @property
    def template(self):
        return self.__template

    @property
    def root(self):
        return self.__root

    @root.setter
    def root(self, value: Element):
        if value.tag != 'html':
            raise ValueError('This Element is not valid to root. Please add the Html Element')

        self.__root = value

    @property
    def status_code(self):
        return self.__status_code

    @status_code.setter
    def status_code(self, code: int):
        if code not in HTTPStatusCode.code_list():
            raise ValueError(f'The code {code} is not a HttpStatusCode')

        self.__status_code = code

    @property
    def events(self):
        from pyweber.core.events import EventBook
        return EventBook

    @property
    def title(self): return self.__title

    @title.setter
    def title(self, value: str):
        self.__title = value

        if hasattr(self, 'root'):
            title = self.root.getElement(by='tag', value='title')

            if title:
                title.content = value if value else title.content

    @property
    def head(self): return self.root.querySelector('head')

    @property
    def body(self): return self.root.querySelector('body')

    @property
    def style(self): return self.root.querySelectorAll('style')[-1]

    def get_icon(self):
        return str(config['app'].get('icon'))

    def parse_html(self, html: str = None):
        if not html: html = self.__template
        return self.__inject_default_elements(root=self.__parse_html(html=html))

    def build_html(self, include_doctype: bool = True):
        html = self.root.to_html()

        if include_doctype:
            html = f'<!DOCTYPE html>\n{html}'

        return html

    def getElement(
        self,
        by: GetBy,
        value: str,
        element: Element = None,
        search_mode: SEARCH_MODE='exact'
    ):
        if not element: element = self.root
        return element.getElement(by=by, value=value, search_mode=search_mode)

    def getElements(
        self,
        by: GetBy,
        value: str,
        element: Element = None,
        search_mode: SEARCH_MODE='exact'
    ):
        if not element: element = self.root
        return  element.getElements(by=by, value=value, search_mode=search_mode)

    def querySelector(
        self,
        selector: str,
        element: Element = None,
        search_mode: SEARCH_MODE='exact'
    ):
        if element is None: element = self.__root
        return element.querySelector(selector=selector, search_mode=search_mode)

    def querySelectorAll(
        self,
        selector: str,
        element: Element = None,
        search_mode: SEARCH_MODE='exact'
    ) -> list[Element]:
        if element is None: element = self.__root
        return element.querySelectorAll(selector=selector, search_mode=search_mode)

    def __parse_html(self, html: str) -> Element:
        if not html.replace('<!DOCTYPE html>', '').strip().startswith('<html'):
            if not html.startswith('<body'):
                html = f'<body>{html}</body>'
            html = f'<html>{html}</html>'

        element = Element.from_html(html=html, include_uuid=self.__include_uuid, **self.kwargs)

        if element.tag == 'html':
            if not element.querySelector('head'): element.childs.insert(0, Element('head'))
            self._apply_document_lang(element)

        return element

    @staticmethod
    def _apply_document_lang(root: Element) -> None:
        """Fill missing ``<html lang>`` from config so spellcheck matches the app language."""
        if root.get_attr('lang'):
            return
        from pyweber.utils.language import configured_document_lang

        lang = configured_document_lang()
        if lang:
            root.set_attr('lang', lang)

    def __create_default_element(self, *args, **kwargs):
        kwargs.setdefault('include_uuid', self.__include_uuid)
        return Element(*args, **kwargs)

    @staticmethod
    def _link_is_favicon(link: Element) -> bool:
        if link.tag != 'link':
            return False
        rel = (link.get_attr('rel') or '').lower()
        href = (link.get_attr('href') or '').lower()
        return (
            'icon' in rel
            or href.endswith('.ico')
            or 'favicon' in href
        )

    @staticmethod
    def _link_is_stylesheet(link: Element) -> bool:
        return link.tag == 'link' and (link.get_attr('rel') or '').lower() == 'stylesheet'

    @staticmethod
    def _is_pyweber_ws_script(child: Element) -> bool:
        src = child.get_attr('src', '') or ''
        return (
            child.tag == 'script'
            and src.startswith('/_pyweber/static/')
            and src.endswith('/.js')
        )

    @staticmethod
    def _is_pyweber_stylesheet(link: Element) -> bool:
        href = link.get_attr('href', '') or ''
        return (
            Template._link_is_stylesheet(link)
            and href.startswith('/_pyweber/static/')
            and href.endswith('/.css')
        )

    def __inject_default_elements(self, root: Element):
        head = root.childs[0]
        has_websocket_script = False
        has_icon = False
        has_description = False
        has_css = False
        has_keywords = False
        has_title = False

        for child in head.childs:
            if self._is_pyweber_ws_script(child):
                has_websocket_script = True

            elif self._link_is_favicon(child):
                has_icon = True

            elif self._link_is_stylesheet(child):
                has_css = True

            elif child.tag == 'meta':
                name = (child.get_attr('name') or '').lower()
                if name == 'description':
                    has_description = True
                elif name == 'keywords':
                    has_keywords = True

            elif child.tag == 'title':
                has_title = child

            if has_websocket_script and has_icon and has_css and has_description and has_keywords and has_title:
                break

        if not has_websocket_script:
            # Reactivity requires stable uuid attrs in HTML. Static pages
            # (include_uuid=False) must not load the WS client — it stamps
            # random uuids and can rewrite documentElement (breaking CSS).
            disable_ws = os.environ.get('PYWEBER_DISABLE_WS', False)
            ws_disabled = disable_ws in [True, 'True', 'true', '1', 1]

            if self.__include_uuid and not ws_disabled:
                head.childs.extend(
                    [
                        self.__create_default_element(
                            tag='script',
                            attrs={'src': f'/_pyweber/static/{str(uuid4())}/.js', 'type': 'text/javascript'}
                        )
                    ]
                )

        if not has_icon:
            head.childs.append(
                self.__create_default_element(
                    tag='link',
                    attrs={'rel': 'icon', 'href': f'{self.__icon.strip()}'.replace('\\', '/')}
                )
            )

        if not has_css:
            head.childs.insert(
                1,
                self.__create_default_element(
                    tag='link',
                    attrs={'rel': 'stylesheet', 'href': f'/_pyweber/static/{str(uuid4())}/.css'}
                )
            )

        if not has_description:
            head.childs.insert(
                0,
                self.__create_default_element(
                    tag='meta',
                    attrs={'name': 'description', 'content': config['app'].get('description')}
                )
            )

        if not has_keywords:
            head.childs.insert(
                0,
                self.__create_default_element(
                    tag='meta',
                    attrs={'name': 'keywords', 'content': ', '.join(config['app'].get('keywords', []))}
                )
            )

        if isinstance(has_title, Element):
            has_title.content = self.title if self.title else has_title.content

        else:
            head.childs.append(
                self.__create_default_element(
                    tag='title',
                    content=self.title if self.title else config.get('app', 'name')
                )
            )

        return root

    def clone(self):
        """Deep-copy the template tree, preserving subclass type when possible.

        Bound event handlers (``self.handler``) are rebound to the clone so
        ``clone_template`` / reconnect sessions still mutate the live tree and
        produce a non-empty DOM diff on ``e.update()``.
        """
        cls = type(self)
        tpl = object.__new__(cls)
        tpl._Template__include_uuid = self._Template__include_uuid
        tpl._Template__template = self._Template__template
        tpl.kwargs = dict(self.kwargs)
        tpl.data = self.data
        tpl._Template__status_code = self._Template__status_code
        tpl._Template__icon = self._Template__icon
        tpl._Template__title = self._Template__title
        tpl._Template__root = self.root.clone

        uuid_map = self._index_elements_by_uuid(tpl.root)

        # Remap ``self.title_el``-style Element refs onto the cloned tree
        if isinstance(tpl._Template__title, Element):
            title_uid = getattr(tpl._Template__title, 'uuid', None)
            if title_uid and title_uid in uuid_map:
                tpl._Template__title = uuid_map[title_uid]

        skip = {
            'kwargs', 'data',
            '_Template__include_uuid', '_Template__template',
            '_Template__status_code', '_Template__icon',
            '_Template__title', '_Template__root',
        }
        for key, val in self.__dict__.items():
            if key in skip:
                continue
            if isinstance(val, Element):
                uid = getattr(val, 'uuid', None)
                if uid and uid in uuid_map:
                    object.__setattr__(tpl, key, uuid_map[uid])
            else:
                try:
                    object.__setattr__(tpl, key, val)
                except AttributeError:
                    tpl.__dict__[key] = val

        self._rebind_events_to_clone(tpl)
        return tpl

    @staticmethod
    def _index_elements_by_uuid(root: Element) -> dict[str, Element]:
        out: dict[str, Element] = {}

        def walk(el: Element) -> None:
            uid = getattr(el, 'uuid', None)
            if uid:
                out[str(uid)] = el
            for child in getattr(el, 'childs', None) or []:
                walk(child)

        if root is not None:
            walk(root)
        return out

    def _rebind_events_to_clone(self, cloned: 'Template') -> None:
        """Point bound methods that closed over ``self`` at ``cloned`` instead."""

        def rebind(el: Element) -> None:
            events = getattr(el, 'events', None)
            if events is not None:
                for name, handler in list(vars(events).items()):
                    if handler is None:
                        continue
                    owner = getattr(handler, '__self__', None)
                    func = getattr(handler, '__func__', None)
                    if owner is self and func is not None:
                        setattr(events, name, func.__get__(cloned, type(cloned)))
            for child in getattr(el, 'childs', None) or []:
                rebind(child)

        rebind(cloned.root)
