System Events
==============

.. note::
   This guide is a work in progress. See :py:mod:`pulsarity.api.events` for
   the event callback registration API reference.

Available ``EventID`` Values
----------------------------

``pulsarity.api.events.EventID`` is a Protocol Buffer enum (defined in
``protobuf/websocket.proto``) used when registering callbacks with
:py:func:`~pulsarity.api.events.register_event_callback` or
:py:func:`~pulsarity.api.events.register_as_callback`:

- **System events:** ``EVENT_HEARTBEAT``, ``EVENT_PERMISSIONS_UPDATE``,
  ``EVENT_STARTUP``, ``EVENT_SHUTDOWN``, ``EVENT_RESTART``, ``EVENT_UI_UPDATE``
- **Race sequence:** ``EVENT_RACE_SCHEDULE``, ``EVENT_RACE_STAGE``,
  ``EVENT_RACE_START``, ``EVENT_RACE_FINISH``, ``EVENT_RACE_STOP``,
  ``EVENT_RACE_PAUSE``, ``EVENT_RACE_RESUME``
- **Database objects:** ``EVENT_PILOT_ADD``, ``EVENT_PILOT_ALTER``,
  ``EVENT_PILOT_DELETE``