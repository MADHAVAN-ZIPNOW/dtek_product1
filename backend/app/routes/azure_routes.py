"""Azure DevOps organisations and projects: the Meetings page lists them so work items go to the right project."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..auth.dependencies import get_ado_client
from ..azure_devops import models as m
from ..azure_devops.client import AzureDevOpsClient
from ..schemas.common import OrganizationQuery

router = APIRouter(prefix="/api/azure", tags=["azure-devops"])

Client = Annotated[AzureDevOpsClient, Depends(get_ado_client)]


@router.get("/organizations", response_model=list[m.Organization], response_model_by_alias=True)
async def organizations(client: Client) -> list[m.Organization]:
    raw = await client.list_organizations()
    return [m.Organization(name=o["accountName"], url=o.get("accountUri")) for o in raw if o.get("accountName")]


@router.get("/projects", response_model=list[m.Project], response_model_by_alias=True)
async def projects(client: Client, organization: OrganizationQuery) -> list[m.Project]:
    raw = await client.list_projects(organization)
    return [m.Project(id=p["id"], name=p["name"], description=p.get("description")) for p in raw]
