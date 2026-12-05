import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_current_user
from src.api.deps import get_query_runtime
from src.api.routers import workspace as routes
from tests.automated.integration.test_analyst_workspace import analyst, DRAFT


def test_http_query_chart_and_project_authorization(analyst, monkeypatch):
    service,runtime,project,owner,*_=analyst
    app=FastAPI()
    app.include_router(routes.router,prefix="/api")
    app.dependency_overrides[routes.workspace]=lambda:service
    app.dependency_overrides[get_query_runtime]=lambda:runtime
    app.dependency_overrides[get_current_user]=lambda:{"id":owner}
    base=f"/api/data-projects/{project}/workspace"
    with TestClient(app) as client:
        saved=client.post(base+"/queries",json={"definition":DRAFT})
        assert saved.status_code==201,saved.text
        query=saved.json()
        invalid=client.post(base+f"/queries/{query['id']}/executions",json={"revision":1,"parameters":{"minimum":"DROP"},"request_key":"bad"})
        assert invalid.status_code==400
        op=client.post(base+f"/queries/{query['id']}/executions",json={"revision":1,"parameters":{"minimum":0},"request_key":"query"}).json()
        def finished(ident):
            for _ in range(1000):
                response=client.get(base+f"/executions/{ident}")
                assert response.status_code==200,response.text
                value=response.json()
                if value["status"] not in ("queued","running","finalizing"):
                    return value
                time.sleep(.02)
            raise AssertionError("HTTP operation did not finish")
        query_op=finished(op["id"])
        assert query_op["status"]=="succeeded",query_op
        result_id=query_op["output"]["result_id"]
        data=client.get(base+f"/results/{result_id}/rows?limit=1")
        assert data.status_code==200 and len(data.json()["rows"])==1
        assert "file_path" not in data.text and "source.db" not in data.text
        candidates=client.get(base+f"/chart-recommendations?result_id={result_id}").json()
        chart=client.post(base+"/charts",json={"definition":{"name":"HTTP chart","result_id":result_id,"spec":candidates[0]["spec"]}})
        assert chart.status_code==201,chart.text
        chart_id=chart.json()["id"]
        rendered=client.post(base+f"/charts/{chart_id}/render",json={"revision":1,"request_key":"render"}).json()
        assert finished(rendered["id"])["status"]=="succeeded"
        html=client.get(base+f"/executions/{rendered['id']}/chart")
        assert html.status_code==200 and "table" in html.text
        assert "default-src 'none'" in html.headers["content-security-policy"]
        from uuid import uuid4
        card_id=uuid4().hex
        dashboard=client.post(base+"/dashboards",json={"definition":{"name":"HTTP board","columns":2,
            "parameters":[{"name":"minimum","label":"最低金额","kind":"number"}],
            "cards":[{"id":card_id,"chart_id":chart_id,"chart_revision":1,"parameter_mapping":{"minimum":"minimum"}}]}})
        assert dashboard.status_code==201,dashboard.text
        dashboard_id=dashboard.json()["id"]
        layout=client.post(base+"/dashboard-layout",json={"charts":[{"chart_id":chart_id,"chart_revision":1}]})
        assert layout.status_code==200 and layout.json()["cards"][0]["span"]==2
        batch=client.post(base+f"/dashboards/{dashboard_id}/refresh",json={"revision":1,"parameters":{"minimum":0},"request_key":"batch"})
        assert batch.status_code==202,batch.text
        published=finished(batch.json()["id"])
        assert published["status"]=="succeeded",published
        batch_html=client.get(base+f"/executions/{published['id']}/cards/{card_id}")
        assert batch_html.status_code==200 and "table" in batch_html.text
        assert "Content-Security-Policy" in batch_html.text
        assert client.get(base+f"/dashboards/{dashboard_id}/batch").json()["id"]==published["id"]
        assert client.get(base+f"/executions/{published['id']}/cards/{uuid4().hex}").status_code==404
        conflict=client.put(base+f"/queries/{query['id']}",json={"definition":DRAFT,"expected_revision":99})
        assert conflict.status_code==409
        app.dependency_overrides[get_current_user]=lambda:{"id":"another-user"}
        for path in ("",f"/queries/{query['id']}",f"/results/{result_id}",f"/executions/{rendered['id']}/chart",
                     f"/dashboards/{dashboard_id}",f"/dashboards/{dashboard_id}/batch",f"/executions/{published['id']}/cards/{card_id}"):
            assert client.get(base+path).status_code==404
