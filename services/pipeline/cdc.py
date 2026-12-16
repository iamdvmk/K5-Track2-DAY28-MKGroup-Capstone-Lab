"""Read Kafka using durable lake offsets, not consumer-group commits."""
import json
import os
import re
import time

from confluent_kafka import Consumer, KafkaException, TopicPartition

from storage import BRONZE, TOPICS

KEYS = {"accounts":"C", "orders":"O", "credit_requests":"R"}


def normalize(topic,partition,offset,key,value):
    if value is None:
        return None  # tombstone follows a separate delete envelope
    envelope = json.loads(value)
    payload = envelope.get("payload",envelope)
    if not isinstance(payload,dict) or payload.get("op") not in ("c","u","r","d"):
        raise ValueError("invalid Debezium operation")
    key_obj = json.loads(key)
    entity = key_obj.get("payload",key_obj)["id"]
    prefix = KEYS[TOPICS[topic]]
    if not isinstance(entity,str) or not re.fullmatch(prefix+r"-[0-9]+",entity):
        raise ValueError("invalid key")
    after = payload.get("after")
    if payload["op"] != "d" and (not isinstance(after,dict) or after.get("id") != entity):
        raise ValueError("missing or mismatched after snapshot")
    source_ms = (payload.get("source") or {}).get("ts_ms") or payload.get("ts_ms") or 0
    return dict(topic=topic,partition_id=partition,offset_id=offset,key_id=entity,op=payload["op"],
                after_json=json.dumps(after,ensure_ascii=False) if after is not None else None,
                source_ms=int(source_ms))


def drain(lake):
    saved = lake.get("state/bronze-offsets.json") or {}
    prior = lake.arrow("bronze/cdc",BRONZE)
    for row in prior.select(["topic","partition_id","offset_id"]).to_pylist():
        key = f'{row["topic"]}:{row["partition_id"]}'
        saved[key] = max(saved.get(key,-1),row["offset_id"])
    consumer = Consumer({"bootstrap.servers":os.getenv("KAFKA_BOOTSTRAP","kafka:9092"),
                         "group.id":"day28-pipeline-manual","enable.auto.commit":False,
                         "enable.auto.offset.store":False,"allow.auto.create.topics":False,
                         "auto.offset.reset":"error"})
    original = saved.copy()
    rows = []
    try:
        topics = consumer.list_topics(timeout=7).topics
        assignments, highs = [], {}
        for topic in TOPICS:
            if topic not in topics or topics[topic].error:
                continue  # initial snapshot can still be creating topics
            for p in topics[topic].partitions:
                low, high = consumer.get_watermark_offsets(TopicPartition(topic,p),timeout=5)
                key = f"{topic}:{p}"
                next_offset = saved.get(key,low-1)+1
                if next_offset < low or next_offset > high:
                    raise RuntimeError(f"Kafka offset out of retention for {key}")
                if next_offset < high:
                    highs[key] = high
                    assignments.append(TopicPartition(topic,p,next_offset))
        if assignments:
            consumer.assign(assignments)
            deadline = time.monotonic()+15
            processed = 0
            while processed < 20000 and highs and time.monotonic() < deadline:
                msg = consumer.poll(0.4)
                if msg is None:
                    continue
                if msg.error():
                    raise KafkaException(msg.error())
                key = f"{msg.topic()}:{msg.partition()}"
                if key not in highs:
                    continue
                try:
                    row = normalize(msg.topic(),msg.partition(),msg.offset(),msg.key(),msg.value())
                    if row is not None:
                        rows.append(row)
                except (ValueError,TypeError,KeyError,AttributeError) as exc:
                    lake.put(f"quarantine/cdc/{key}-{msg.offset()}.json",{
                        "topic":msg.topic(),"partition":msg.partition(),"offset":msg.offset(),"error":type(exc).__name__})
                saved[key] = msg.offset()
                processed += 1
                if msg.offset()+1 >= highs[key]:
                    del highs[key]
    finally:
        consumer.close()
    lake.write("bronze/cdc",rows,BRONZE,append=True)
    if saved != original:
        lake.put("state/bronze-offsets.json",saved)
    return {"changed": bool(rows), "rowCount":len(rows), "bronze_watermark":saved}
