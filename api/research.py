"""Offline research HTTP boundary; research code runs only in a clean child."""
from functools import lru_cache
import os

from fastapi import APIRouter, Body, HTTPException

from services.research_dashboard import DashboardError, REPOSITORY, ResearchDashboard

router = APIRouter(prefix='/api/research', tags=['research'])


@lru_cache(maxsize=1)
def get_dashboard():
    return ResearchDashboard(os.environ.get('RESEARCH_DASHBOARD_ROOT') or REPOSITORY/'data/research')


def _call(method, *args):
    try:
        return getattr(get_dashboard(), method)(*args)
    except DashboardError as error:
        raise HTTPException(status_code=error.status, detail=error.code) from None


@router.get('/catalog')
def catalog():
    return _call('catalog')


@router.get('/jobs')
def jobs():
    return {'items': _call('jobs')}


@router.get('/jobs/{identifier}')
def job(identifier: str):
    return _call('job', identifier)


@router.post('/jobs', status_code=202)
def submit(payload: object = Body(...)):
    # Validate a small, exact allowlist in the shared boundary, without Pydantic
    # coercion or reflecting untrusted input/config contents into HTTP errors.
    return _call('submit', payload)
