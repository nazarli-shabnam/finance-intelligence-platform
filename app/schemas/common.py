"""Schemas shared by several endpoints."""

import datetime as dt

from pydantic import BaseModel


class Period(BaseModel):
    date_from: dt.date
    date_to: dt.date
