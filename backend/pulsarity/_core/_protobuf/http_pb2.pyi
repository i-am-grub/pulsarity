from pulsarity._core._protobuf import ui_pb2 as _ui_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class WebSocketAccess(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    WEBSOCKET_ACCESS_UNSPECIFIED: _ClassVar[WebSocketAccess]
    WEBSOCKET_ACCESS_NONE: _ClassVar[WebSocketAccess]
    WEBSOCKET_ACCESS_SIMPLEX: _ClassVar[WebSocketAccess]
    WEBSOCKET_ACCESS_DUPLEX: _ClassVar[WebSocketAccess]
WEBSOCKET_ACCESS_UNSPECIFIED: WebSocketAccess
WEBSOCKET_ACCESS_NONE: WebSocketAccess
WEBSOCKET_ACCESS_SIMPLEX: WebSocketAccess
WEBSOCKET_ACCESS_DUPLEX: WebSocketAccess

class UserInfo(_message.Message):
    __slots__ = ("authenticated", "auth_id", "username", "dispay_name", "permissions", "websocket_access")
    AUTHENTICATED_FIELD_NUMBER: _ClassVar[int]
    AUTH_ID_FIELD_NUMBER: _ClassVar[int]
    USERNAME_FIELD_NUMBER: _ClassVar[int]
    DISPAY_NAME_FIELD_NUMBER: _ClassVar[int]
    PERMISSIONS_FIELD_NUMBER: _ClassVar[int]
    WEBSOCKET_ACCESS_FIELD_NUMBER: _ClassVar[int]
    authenticated: bool
    auth_id: str
    username: str
    dispay_name: str
    permissions: _containers.RepeatedScalarFieldContainer[str]
    websocket_access: WebSocketAccess
    def __init__(self, authenticated: _Optional[bool] = ..., auth_id: _Optional[str] = ..., username: _Optional[str] = ..., dispay_name: _Optional[str] = ..., permissions: _Optional[_Iterable[str]] = ..., websocket_access: _Optional[_Union[WebSocketAccess, str]] = ...) -> None: ...

class AuthenticatedResponse(_message.Message):
    __slots__ = ("status", "userinfo")
    STATUS_FIELD_NUMBER: _ClassVar[int]
    USERINFO_FIELD_NUMBER: _ClassVar[int]
    status: bool
    userinfo: UserInfo
    def __init__(self, status: _Optional[bool] = ..., userinfo: _Optional[_Union[UserInfo, _Mapping]] = ...) -> None: ...

class LoginRequest(_message.Message):
    __slots__ = ("username", "password")
    USERNAME_FIELD_NUMBER: _ClassVar[int]
    PASSWORD_FIELD_NUMBER: _ClassVar[int]
    username: str
    password: str
    def __init__(self, username: _Optional[str] = ..., password: _Optional[str] = ...) -> None: ...

class LoginResponse(_message.Message):
    __slots__ = ("password_reset_required", "userinfo")
    PASSWORD_RESET_REQUIRED_FIELD_NUMBER: _ClassVar[int]
    USERINFO_FIELD_NUMBER: _ClassVar[int]
    password_reset_required: bool
    userinfo: UserInfo
    def __init__(self, password_reset_required: _Optional[bool] = ..., userinfo: _Optional[_Union[UserInfo, _Mapping]] = ...) -> None: ...

class ResetPasswordRequest(_message.Message):
    __slots__ = ("old_password", "new_password")
    OLD_PASSWORD_FIELD_NUMBER: _ClassVar[int]
    NEW_PASSWORD_FIELD_NUMBER: _ClassVar[int]
    old_password: str
    new_password: str
    def __init__(self, old_password: _Optional[str] = ..., new_password: _Optional[str] = ...) -> None: ...

class ServerData(_message.Message):
    __slots__ = ("version", "server_name", "language_version", "language_packs")
    VERSION_FIELD_NUMBER: _ClassVar[int]
    SERVER_NAME_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_VERSION_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_PACKS_FIELD_NUMBER: _ClassVar[int]
    version: str
    server_name: str
    language_version: str
    language_packs: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, version: _Optional[str] = ..., server_name: _Optional[str] = ..., language_version: _Optional[str] = ..., language_packs: _Optional[_Iterable[str]] = ...) -> None: ...

class LocalizationData(_message.Message):
    __slots__ = ("messages", "pluralization")
    class MessagesEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    class PluralizationEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    MESSAGES_FIELD_NUMBER: _ClassVar[int]
    PLURALIZATION_FIELD_NUMBER: _ClassVar[int]
    messages: _containers.ScalarMap[str, str]
    pluralization: _containers.ScalarMap[str, str]
    def __init__(self, messages: _Optional[_Mapping[str, str]] = ..., pluralization: _Optional[_Mapping[str, str]] = ...) -> None: ...

class RegisteredTimer(_message.Message):
    __slots__ = ("uid", "display_name_key", "description_key")
    UID_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_KEY_FIELD_NUMBER: _ClassVar[int]
    DESCRIPTION_KEY_FIELD_NUMBER: _ClassVar[int]
    uid: str
    display_name_key: str
    description_key: str
    def __init__(self, uid: _Optional[str] = ..., display_name_key: _Optional[str] = ..., description_key: _Optional[str] = ...) -> None: ...

class RegisteredTimers(_message.Message):
    __slots__ = ("timers",)
    TIMERS_FIELD_NUMBER: _ClassVar[int]
    timers: _containers.RepeatedCompositeFieldContainer[RegisteredTimer]
    def __init__(self, timers: _Optional[_Iterable[_Union[RegisteredTimer, _Mapping]]] = ...) -> None: ...

class ActiveTimer(_message.Message):
    __slots__ = ("id", "uid", "display_name_key", "index", "connection_status", "node_count")
    ID_FIELD_NUMBER: _ClassVar[int]
    UID_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_KEY_FIELD_NUMBER: _ClassVar[int]
    INDEX_FIELD_NUMBER: _ClassVar[int]
    CONNECTION_STATUS_FIELD_NUMBER: _ClassVar[int]
    NODE_COUNT_FIELD_NUMBER: _ClassVar[int]
    id: str
    uid: str
    display_name_key: str
    index: int
    connection_status: str
    node_count: int
    def __init__(self, id: _Optional[str] = ..., uid: _Optional[str] = ..., display_name_key: _Optional[str] = ..., index: _Optional[int] = ..., connection_status: _Optional[str] = ..., node_count: _Optional[int] = ...) -> None: ...

class ActiveTimers(_message.Message):
    __slots__ = ("timers",)
    TIMERS_FIELD_NUMBER: _ClassVar[int]
    timers: _containers.RepeatedCompositeFieldContainer[ActiveTimer]
    def __init__(self, timers: _Optional[_Iterable[_Union[ActiveTimer, _Mapping]]] = ...) -> None: ...

class CreateTimerRequest(_message.Message):
    __slots__ = ("uid", "config")
    UID_FIELD_NUMBER: _ClassVar[int]
    CONFIG_FIELD_NUMBER: _ClassVar[int]
    uid: str
    config: _ui_pb2.UIFormSubmission
    def __init__(self, uid: _Optional[str] = ..., config: _Optional[_Union[_ui_pb2.UIFormSubmission, _Mapping]] = ...) -> None: ...

class CreateTimerResponse(_message.Message):
    __slots__ = ("id",)
    ID_FIELD_NUMBER: _ClassVar[int]
    id: str
    def __init__(self, id: _Optional[str] = ...) -> None: ...

class ReorderTimersRequest(_message.Message):
    __slots__ = ("timer_ids",)
    TIMER_IDS_FIELD_NUMBER: _ClassVar[int]
    timer_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, timer_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class RegisteredRuleset(_message.Message):
    __slots__ = ("uid", "display_name_key", "description_key")
    UID_FIELD_NUMBER: _ClassVar[int]
    DISPLAY_NAME_KEY_FIELD_NUMBER: _ClassVar[int]
    DESCRIPTION_KEY_FIELD_NUMBER: _ClassVar[int]
    uid: str
    display_name_key: str
    description_key: str
    def __init__(self, uid: _Optional[str] = ..., display_name_key: _Optional[str] = ..., description_key: _Optional[str] = ...) -> None: ...

class RegisteredRulesets(_message.Message):
    __slots__ = ("rulesets",)
    RULESETS_FIELD_NUMBER: _ClassVar[int]
    rulesets: _containers.RepeatedCompositeFieldContainer[RegisteredRuleset]
    def __init__(self, rulesets: _Optional[_Iterable[_Union[RegisteredRuleset, _Mapping]]] = ...) -> None: ...

class RaceFormatData(_message.Message):
    __slots__ = ("id", "name", "stage_time_sec", "random_stage_delay", "unlimited_time", "race_time_sec", "overtime_sec", "ruleset_id")
    ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    STAGE_TIME_SEC_FIELD_NUMBER: _ClassVar[int]
    RANDOM_STAGE_DELAY_FIELD_NUMBER: _ClassVar[int]
    UNLIMITED_TIME_FIELD_NUMBER: _ClassVar[int]
    RACE_TIME_SEC_FIELD_NUMBER: _ClassVar[int]
    OVERTIME_SEC_FIELD_NUMBER: _ClassVar[int]
    RULESET_ID_FIELD_NUMBER: _ClassVar[int]
    id: int
    name: str
    stage_time_sec: int
    random_stage_delay: int
    unlimited_time: bool
    race_time_sec: int
    overtime_sec: int
    ruleset_id: str
    def __init__(self, id: _Optional[int] = ..., name: _Optional[str] = ..., stage_time_sec: _Optional[int] = ..., random_stage_delay: _Optional[int] = ..., unlimited_time: _Optional[bool] = ..., race_time_sec: _Optional[int] = ..., overtime_sec: _Optional[int] = ..., ruleset_id: _Optional[str] = ...) -> None: ...

class RaceFormats(_message.Message):
    __slots__ = ("formats",)
    FORMATS_FIELD_NUMBER: _ClassVar[int]
    formats: _containers.RepeatedCompositeFieldContainer[RaceFormatData]
    def __init__(self, formats: _Optional[_Iterable[_Union[RaceFormatData, _Mapping]]] = ...) -> None: ...

class RaceFormatRequest(_message.Message):
    __slots__ = ("name", "stage_time_sec", "random_stage_delay", "unlimited_time", "race_time_sec", "overtime_sec", "ruleset_id", "custom_fields")
    NAME_FIELD_NUMBER: _ClassVar[int]
    STAGE_TIME_SEC_FIELD_NUMBER: _ClassVar[int]
    RANDOM_STAGE_DELAY_FIELD_NUMBER: _ClassVar[int]
    UNLIMITED_TIME_FIELD_NUMBER: _ClassVar[int]
    RACE_TIME_SEC_FIELD_NUMBER: _ClassVar[int]
    OVERTIME_SEC_FIELD_NUMBER: _ClassVar[int]
    RULESET_ID_FIELD_NUMBER: _ClassVar[int]
    CUSTOM_FIELDS_FIELD_NUMBER: _ClassVar[int]
    name: str
    stage_time_sec: int
    random_stage_delay: int
    unlimited_time: bool
    race_time_sec: int
    overtime_sec: int
    ruleset_id: str
    custom_fields: _ui_pb2.UIFormSubmission
    def __init__(self, name: _Optional[str] = ..., stage_time_sec: _Optional[int] = ..., random_stage_delay: _Optional[int] = ..., unlimited_time: _Optional[bool] = ..., race_time_sec: _Optional[int] = ..., overtime_sec: _Optional[int] = ..., ruleset_id: _Optional[str] = ..., custom_fields: _Optional[_Union[_ui_pb2.UIFormSubmission, _Mapping]] = ...) -> None: ...
