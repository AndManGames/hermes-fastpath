"""Replay real offline agent results through Hermes v1.1.1 delivery seams, no live transport."""

import asyncio
import logging
import tempfile
from collections import Counter
from types import SimpleNamespace


def probe(response, deltas, label):
    from gateway.config import PlatformConfig
    from gateway.platforms.base import (
        BasePlatformAdapter,
        MessageEvent,
        MessageType,
        SendResult,
        SessionSource,
    )
    from gateway.run_turn import GatewayTurnMixin
    from gateway.run_turn_persistence import GatewayTurnPersistenceMixin
    from gateway.run_turn_runner import TurnRunner
    from gateway.run_voice import GatewayVoiceMixin
    from gateway.stream_consumer import GatewayStreamConsumer, StreamConsumerConfig

    class Capture(logging.Handler):
        def emit(self, record):
            if (
                "Normal final-send NOT suppressed despite active stream consumer"
                in record.getMessage()
            ):
                counts["warning"] += 1

    class Gadget(BasePlatformAdapter):
        async def connect(self):
            return True

        async def disconnect(self):
            pass

        async def get_chat_info(self, chat_id):
            return {}

        async def send(self, *args, **kwargs):
            counts["stream_send"] += 1
            return SendResult(success=True, message_id="preview")

        async def edit_message(self, *args, **kwargs):
            counts["edit"] += 1
            return SendResult(success=True, message_id="preview")

        async def send_voice(self, **kwargs):
            counts["audio"] += 1
            return SendResult(success=True, message_id="audio")

        def _should_auto_tts_for_chat(self, chat_id):
            return True

        def _start_typing_refresh(self, *args):
            return None

        async def _synthesize_auto_tts(self, text, source=None):
            counts["tts"] += 1
            with tempfile.NamedTemporaryFile(delete=False) as audio:
                return ([audio.name], None)

        async def send_final_ledgered(self, event, session_key, text, metadata, **kwargs):
            assert text == response["final_response"]
            counts["normal_final"] += 1
            return (SendResult(success=True, message_id="final"), self)

    async def run(streaming):
        platform = SimpleNamespace(value="gadget")
        adapter = Gadget(PlatformConfig(), platform)
        source = SessionSource(platform=platform, chat_id="fixture", user_id="fixture")
        result = dict(response)
        stream = None
        if streaming:
            stream = GatewayStreamConsumer(
                adapter, source.chat_id, StreamConsumerConfig(edit_interval=0, buffer_threshold=1)
            )
            task = asyncio.create_task(stream.run())
            for delta in deltas:
                if delta:
                    counts["delta"] += 1
                    stream.on_delta(delta)
                    await asyncio.sleep(0.08)
            TurnRunner._finish_stream_consumer(
                SimpleNamespace(_ctx=SimpleNamespace(result_holder=[None])), result, [], stream
            )
            await asyncio.wait_for(task, 5)
        ctx = SimpleNamespace(stream_consumer_holder=[stream], source=source, session_key="probe")

        class Runner(GatewayTurnPersistenceMixin, GatewayVoiceMixin):
            _run_agent_stream_confirmed_final_delivery = staticmethod(
                GatewayTurnMixin._run_agent_stream_confirmed_final_delivery
            )

            def _delivery_adapter_for(self, source):
                return adapter

            def _voice_realtime_controller_for_event(self, event):
                return None

            def _reply_will_be_spoken(self, *args):
                return True

            async def _send_voice_reply(self, event, text):
                paths, _ = await adapter._synthesize_auto_tts(text, source)
                for path in paths:
                    await adapter.send_voice(chat_id=source.chat_id, audio_path=path)

            def _event_thread_metadata(self, *args):
                return {}

            async def _deliver_media_from_response(self, *args, **kwargs):
                return False

        runner = Runner()
        await GatewayTurnMixin._run_agent_mark_streamed_delivery(runner, result, ctx)

        async def handler(event):
            return await runner._hmwa_deliver_turn_response(
                event,
                source,
                None,
                "probe",
                None,
                result,
                result["messages"],
                result["final_response"],
                "",
                False,
            )

        adapter._message_handler = handler
        await adapter._process_message_in_task(
            MessageEvent(text="fixture", source=source, message_type=MessageType.VOICE), "probe"
        )
        print(f"delivery {label} stream={streaming}: {dict(counts)}")
        assert counts["normal_final"] + counts["stream_send"] == 1
        assert counts["tts"] == counts["audio"] == 1
        if label == "block":
            assert not counts["delta"] and not counts["edit"] and counts["normal_final"] == 1
            assert counts["warning"] == int(streaming)

    logger = logging.getLogger("gateway.run")
    capture = Capture()
    logger.addHandler(capture)
    try:
        for enabled in (False, True):
            counts = Counter()
            asyncio.run(run(enabled))
    finally:
        logger.removeHandler(capture)
