import os
import re
from uuid import uuid4
from typing import Union, Any, Literal
from pyweber.utils.loads import LoadStaticFiles
from pyweber.utils.types import HTMLTag, GetBy
from pyweber.models.file import File
from pyweber.models.element import (
    ElementConstrutor,
    TemplateEvents,
    ChildElements,
    WHITESPACE_SENSITIVE_TAGS,
    normalize_preserved_inner_text,
)
from pyweber.core.html_parser import ParsedNode, parse_html

SEARCH_MODE = Literal['exact', 'regex', 'contains', 'startswith', 'endswith']

class Element(ElementConstrutor):
    def __init__(
        self,
        tag: HTMLTag,
        childs: ChildElements = None,
        id: str = None,
        content: Any = None,
        value: Any = None,
        classes: list[str] = None,
        style: dict[str, str] = None,
        attrs: dict[str, str] = None,
        events: TemplateEvents = None,
        data: Any = None,
        sanitize: bool = True,
        files: list[File] = None,
        include_uuid: bool = True,
        **kwargs: str
    ):
        super().__init__(
            tag=tag,
            childs=childs,
            id=id,
            content=content,
            value=value,
            classes=classes,
            style=style,
            attrs=attrs,
            events=events,
            sanitize=sanitize,
            files=files,
            include_uuid=include_uuid,
            **kwargs
        )
        self.uuid = getattr(self, 'uuid', None) or str(uuid4())
        self.data = data
        self.__element_methods: dict[str, dict[str, Any]] = {}

    @property
    def parent(self):
        return self.__parent

    @parent.setter
    def parent(self, value: 'Element'):
        if value is None:
            self.__parent = None
            return

        if not isinstance(value, Element):
            raise TypeError("Parent must be an Element instance")

        self.__parent = value

    @property
    def childs(self):
        return self.__childs

    @childs.setter
    def childs(self, value: ChildElements):
        if not isinstance(value, (list, ChildElements)):
            raise TypeError(f"Children must be a ChildElements instances, but got {type(value).__name__}")

        value = self.__render_dynamic_elements(childs=value)

        self.__childs = value

    @property
    def index(self) -> Union[int, None]:
        return self.parent.childs.index(self) if self.parent else None

    def first_child(self) -> Union['Element', None]:
        return self.childs[0] if self.childs else None

    def last_child(self) -> Union['Element', None]:
        return self.childs[-1] if self.childs else None

    def previous_child(self) -> Union['Element', None]:
        if self.parent:
            return self.parent.childs[self.index-1] if len(self.parent.childs) > 0 else None

    def next_child(self) ->Union['Element', None]:
        if self.parent:
            return self.parent.childs[self.index+1] if len(self.parent.childs) >= self.index+1 else None

    def add_child(self, child: 'Element'):
        if not isinstance(child,  Element):
            raise TypeError("Child must be Element instances")

        self.__childs.append(child)

    def remove_child(self, child: 'Element'):
        if child not in self.__childs:
            raise IndexError('Child not defined for this parent Element')

        self.__childs.remove(child)
        child.parent = None

    def pop_child(self, index: int = -1):
        if not isinstance(index, int):
            raise TypeError(f'Index must be a integer, but you got {type(index).__name__}')

        return self.__childs.pop(index)

    def remove(self):
        if self.parent:
            self.parent.remove_child(self)

    def focus(self):
        self.set_selection_range(self.selection_end, self.selection_end)
        self.__set_element_methods(method='focus')

    def blur(self):
        self.__set_element_methods(method='blur')

    def select(self):
        self.__set_element_methods(method='select')

    def click(self):
        self.__set_element_methods(method='click')

    def scroll_into_view(
        self,
        behavior: Literal['instant', 'smooth'] = 'instant',
        block: Literal['start', 'center', 'end'] = 'start'
    ):
        self.__set_element_methods(method='scrollIntoView', behavior=behavior, block=block)

    def set_selection_range(self, start: int, end: str):
        self.__set_element_methods(method='setSelectionRange', start=start, end=end)

    def getElement(self, by: GetBy, value: str, element: 'Element' = None, search_mode: SEARCH_MODE = 'exact') -> 'Element':
        results = self.getElements(by=by, value=value, element=element, search_mode=search_mode)

        return results[0] if results else None

    def getElements(
        self,
        by: GetBy,
        value: str,
        element: 'Element' = None,
        search_mode: SEARCH_MODE = 'exact'
    ) -> list['Element']:

        def matches(target, val) -> bool:
            if target is None: return False

            # Lista (classes)
            if isinstance(target, list):
                search_classes = val.split()  # classes que o utilizador passou
                match search_mode:
                    case 'exact':      return set(search_classes) <= set(target)
                    case 'regex':      return all(any(re.search(cls, t) for t in target) for cls in search_classes)
                    case 'contains':   return all(any(cls in t for t in target) for cls in search_classes)
                    case 'startswith': return all(any(t.startswith(cls) for t in target) for cls in search_classes)
                    case 'endswith':   return all(any(t.endswith(cls) for t in target) for cls in search_classes)

            # Dict (attrs, style)
            if isinstance(target, dict):
                conditions = [pair.strip() for pair in val.split(';') if pair.strip()]

                match search_mode:
                    case 'exact':
                        for condition in conditions:
                            key, _, v = condition.partition(':')
                            if not v: key, _, v = condition.partition('=')
                            if not v:
                                if key.strip() not in target: return False
                            elif target.get(key.strip()) != v.strip():
                                return False
                        return True

                    case 'regex':
                        return all(
                            any(re.search(cond, k) or re.search(cond, str(v)) for k, v in target.items())
                            for cond in conditions
                        )
                    case 'contains':
                        return all(
                            any(cond in k or cond in str(v) for k, v in target.items())
                            for cond in conditions
                        )
                    case 'startswith':
                        return all(
                            any(k.startswith(cond) or str(v).startswith(cond) for k, v in target.items())
                            for cond in conditions
                        )
                    case 'endswith':
                        return all(
                            any(k.endswith(cond) or str(v).endswith(cond) for k, v in target.items())
                            for cond in conditions
                        )

            # String (id, tag, content, etc)
            target = str(target)
            match search_mode:
                case 'exact':      return target == val
                case 'regex':      return bool(re.search(val, target))
                case 'contains':   return val in target
                case 'startswith': return target.startswith(val)
                case 'endswith':   return target.endswith(val)

            return False

        element = element or self
        results: list['Element'] = []

        if isinstance(by, GetBy):
            by: str = by.value

        if by == 'classes':
            if matches(element.classes, value):
                results.append(element)

        elif by in ['attrs', 'style']:
            if matches(getattr(element, by, {}), value):
                results.append(element)

        elif matches(getattr(element, by, None), value):
            results.append(element)

        if element.childs:
            for child in element.childs:
                results.extend(self.getElements(by=by, value=value, element=child, search_mode=search_mode))

        return results

    def querySelector(self, selector: str, element: 'Element' = None, search_mode: SEARCH_MODE = 'exact') -> 'Element':
        results = self.querySelectorAll(selector=selector, element=element, search_mode=search_mode)
        return results[0] if results else None

    def querySelectorAll(self, selector: str, element: 'Element' = None, search_mode: SEARCH_MODE = 'exact') -> list['Element']:
        element = element or self

        if selector.startswith('.'):
            classes = ' '.join(selector.split('.')).strip()
            return self.getElements(by=GetBy.classes, value=classes, element=element, search_mode=search_mode)

        elif selector.startswith('#'):
            return self.getElements(by='id', value=selector[1:].strip(), element=element, search_mode=search_mode)

        elif selector.startswith('['):
            sel = selector.removeprefix('[').removesuffix(']')
            return self.getElements(by='attrs', value=sel, element=element, search_mode=search_mode)

        return self.getElements(by='tag', value=selector.strip(), element=element, search_mode=search_mode)

    @property
    def clone(self):
        from pyweber.core.events import TemplateEvents

        element = self
        cls = type(self)
        attrs_data = self.__deepy_clone(element.attrs)

        init_kwargs = dict(
            tag=element.tag,
            id=element.id,
            content=element.content,
            value=element.value,
            classes=self.__deepy_clone(element.classes),
            style=self.__deepy_clone(element.style),
            # Form/Input/Label/… attrs setters reject non-empty dicts. Pass {}
            # during Element.__init__ and restore snapshot afterwards.
            attrs={} if cls is not Element else attrs_data,
            events=TemplateEvents(**element.events.__dict__),
            sanitize=getattr(element, 'sanitize', True),
            files=list(getattr(element, 'files', []) or []),
            include_uuid=getattr(element, 'include_uuid', True),
            **element.kwargs,
        )

        if cls is Element:
            cln = Element(**init_kwargs)
        else:
            # Avoid subclass __init__ (would rebuild a different tree).
            cln = object.__new__(cls)
            Element.__init__(cln, childs=None, data=getattr(element, 'data', None), **init_kwargs)
            self._restore_cloned_attrs(cln, attrs_data)

        cln.uuid = element.uuid
        cln.parent = None
        cln.template = getattr(element, 'template', None)
        cln.data = getattr(element, 'data', None)
        cln._Element__element_methods = self.__deepy_clone(self.__element_methods)

        uuid_map: dict[str, Element] = {cln.uuid: cln} if cln.uuid else {}
        for child in element.childs:
            child_clone = child.clone
            cln.childs.append(child_clone)
            if child_clone.uuid:
                uuid_map[child_clone.uuid] = child_clone
            # Index deep descendants for subclass ref remapping
            stack = list(child_clone.childs)
            while stack:
                node = stack.pop()
                if node.uuid:
                    uuid_map[node.uuid] = node
                stack.extend(node.childs)

        if cls is not Element:
            skip = {
                'kwargs', 'tag', 'id', 'attrs', 'style', 'content', 'value',
                'classes', 'parent', 'data', 'files', 'events', 'childs',
                'include_uuid', 'sanitize', 'uuid', 'template',
            }
            for key, val in element.__dict__.items():
                if key in skip or key.startswith('_Element') or key.startswith('_ElementConstrutor'):
                    continue
                # Already restored via _restore_cloned_attrs (avoid sharing the live dict)
                if key.endswith('__attrs'):
                    continue
                if isinstance(val, Element) and val.uuid and val.uuid in uuid_map:
                    object.__setattr__(cln, key, uuid_map[val.uuid])
                elif not isinstance(val, Element):
                    try:
                        object.__setattr__(cln, key, val)
                    except AttributeError:
                        cln.__dict__[key] = val

        return cln

    def get_element_methods(self):
        return self.__element_methods

    def __set_element_methods(self, method: str, **kwargs):
        self.__element_methods[method] = kwargs

    def remove_element_methods(self, method: Any = None):
        if not method:
            self.__element_methods.clear()
            return

        self.__element_methods.pop(method, None)

    def __render_dynamic_elements(self, childs: ChildElements | list):
        new_childs: ChildElements = ChildElements(self)
        if childs:
            for child in childs:
                if isinstance(child, str):
                    if not child.startswith('{{') or not child.endswith('}}'):
                        raise ValueError("{} must be starts with '{{' and ends with '}}'".format(child))

                    key = child.removeprefix('{{').removesuffix('}}').strip()
                    element = self.kwargs.get(key, None)

                    if not element:
                        self.content = (self.content or '') + child

                    elif isinstance(element, ElementConstrutor):
                        new_childs.append(element)

                elif isinstance(child, ElementConstrutor):
                    new_childs.append(child)

                else:
                    raise TypeError(f'all childs must be str or Element instances, but got {type(child).__name__}')

        return new_childs

    @classmethod
    def from_html(cls, html: str, include_uuid: bool = True, **kwargs):
        root = parse_html(cls.read_file(html).strip())
        return cls._create_element(HTMLElement=root, parent=None, include_uuid=include_uuid, **kwargs)

    @classmethod
    def _create_element(cls, HTMLElement: ParsedNode, parent=None, include_uuid: bool = True, **kwargs):

        def gettail(val):
            try:
                return val.strip()
            except Exception:
                return val

        name = 'comment' if HTMLElement.is_comment else HTMLElement.tag
        attrib = dict(HTMLElement.attrib)

        id_ = cls.render_dynamic_values(attrib.pop('id', None), **kwargs)
        class_str = cls.render_dynamic_values(attrib.pop('class', None), **kwargs)
        classes = class_str.split() if class_str else []

        style_str = cls.render_dynamic_values(attrib.pop('style', None), **kwargs)
        style_dict = {}
        if style_str:
            for pair in [s.strip() for s in style_str.split(';') if s.strip()]:
                if ':' in pair:
                    k, v = pair.split(':', 1)
                    style_dict[k.strip()] = v.strip()

        uuid = attrib.pop('uuid', None)
        value = cls.render_dynamic_values(attrib.pop('value', None), **kwargs)

        content = cls.render_dynamic_values(HTMLElement.text or None, **kwargs)
        if str(name).lower() in WHITESPACE_SENSITIVE_TAGS:
            content = normalize_preserved_inner_text(content)

        events_dict = {k[1:]: attrib.pop(k) for k in list(attrib) if k.startswith('_on')}
        event_obj = TemplateEvents()
        for key, event in events_dict.items():
            if hasattr(event_obj, key):
                setattr(event_obj, key, event)

        attrs = {
            cls.render_dynamic_values(c, **kwargs): cls.render_dynamic_values(v, **kwargs)
            for c, v in attrib.items()
        }

        element = cls(
            tag=name,
            id=id_,
            classes=classes,
            value=value,
            content=content,
            events=event_obj,
            style=style_dict,
            attrs=attrs,
            childs=None,
            sanitize=True,
            files=[],
            include_uuid=include_uuid,
            **kwargs
        )
        element.parent = parent
        element.uuid = uuid

        if element.tag == 'select' and value:
            __xyza = value

        for child in HTMLElement.getchildren():
            child_el = cls._create_element(
                HTMLElement=child,
                parent=element,
                include_uuid=include_uuid,
                **kwargs
            )
            element.childs.append(child_el)
            get_tail = gettail(child.tail)

            if get_tail:
                uuid_child = "{{" + child_el.uuid + "}}"
                element.content = cls.render_dynamic_values(
                    content=(element.content or '') + f"{uuid_child} {get_tail}",
                    **kwargs
                )

        if element.tag == 'select' and element.childs:
            try:
                element.value = __xyza
            except Exception:
                pass
        return element

    @classmethod
    def read_file(cls, file_path: str) -> str:
        if file_path.endswith('.html'):
            path = os.path.join('templates', file_path) if not os.path.isfile(file_path) else file_path
            if not os.path.isfile(path):
                from pyweber.packaging.paths import packaged_runtime, resolve_existing

                if packaged_runtime():
                    found = resolve_existing(path) or resolve_existing(file_path)
                    if found is not None:
                        path = str(found)

            try: return LoadStaticFiles(path=path).load
            except FileNotFoundError: raise FileNotFoundError(f'{path} not found, please include on templates path')

        return file_path

    def __deepy_clone(self, obj):
        if isinstance(obj, list):
            return [self.__deepy_clone(item) for item in obj]
        elif isinstance(obj, dict):
            return {chave: self.__deepy_clone(valor) for chave, valor in obj.items()}
        else:
            return obj

    @staticmethod
    def _restore_cloned_attrs(cln: 'Element', attrs_data: dict) -> None:
        """Write attrs onto subclass private storage (``_Form__attrs``, etc.)."""
        attrs_data = dict(attrs_data or {})
        for klass in type(cln).__mro__:
            if klass is ElementConstrutor:
                object.__setattr__(cln, '_ElementConstrutor__attrs', attrs_data)
                return
            if 'attrs' in klass.__dict__:
                object.__setattr__(cln, f'_{klass.__name__}__attrs', attrs_data)
                return
        object.__setattr__(cln, '_ElementConstrutor__attrs', attrs_data)


    def __str__(self):
        return self.to_html()
