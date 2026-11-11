"""Compiled patterns for the supported health measurements."""

from __future__ import annotations

import re


OWNER_PATTERN = re.compile(
    r"(?P<owner>爸爸|妈妈|爷爷|奶奶|外公|外婆|哥哥|弟弟|姐姐|妹妹)"
)
PRESSURE_EXPLICIT = re.compile(
    r"高压[^\d]{0,8}(?P<high>\d{2,3})[^\d]{0,12}低压[^\d]{0,8}(?P<low>\d{2,3})"
)
PRESSURE_PAIR = re.compile(
    r"血压[^\d]{0,12}(?P<high>\d{2,3})\s*(?:/|比|和|、|,|，|\s)\s*(?P<low>\d{2,3})"
)
GLUCOSE = re.compile(r"(?:空腹|餐后)?血糖(?:值)?[^\d]{0,10}(?P<value>\d{1,2}(?:\.\d+)?)")
HEART_RATE = re.compile(r"(?:心率|脉搏)[^\d]{0,10}(?P<value>\d{2,3})")
TEMPERATURE = re.compile(r"(?:体温|温度)[^\d]{0,10}(?P<value>\d{2}(?:\.\d+)?)")
WEIGHT = re.compile(r"体重[^\d]{0,10}(?P<value>\d{1,3}(?:\.\d+)?)\s*(?P<unit>kg|斤)?")
HEIGHT_METERS_SPOKEN = re.compile(r"身高[^\d]{0,10}(?P<meters>\d)\s*米\s*(?P<centimeters>\d{1,2})")
HEIGHT = re.compile(
    r"身高[^\d]{0,10}(?P<value>\d{1,3}(?:\.\d+)?)\s*(?P<unit>cm|米|m)?"
)
