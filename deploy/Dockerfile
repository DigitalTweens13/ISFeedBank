FROM node:24-bookworm-slim AS ui
WORKDIR /ui
COPY src/individual/FECode/web/package*.json ./
COPY src/individual/FECode/web/mobile/package*.json ./mobile/
RUN npm ci --no-fund --no-audit --ignore-scripts && npm ci --prefix mobile --no-fund --no-audit --ignore-scripts
COPY docs/packages/contracts/typescript/src/api.ts /docs/packages/contracts/typescript/src/api.ts
COPY src/individual/FECode/web/ .
RUN npm run build && npm run preview:mobile

FROM python:3.12-slim-bookworm AS common
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --create-home --uid 10001 bank && pip install --no-cache-dir 'jsonschema[format]>=4.23,<5' 'pika>=1.3,<2' 'httpx>=0.27,<1'
WORKDIR /opt/bank
COPY src/individual/DQCode/DQ_Zatsepina_Sprint3/message_broker ./message_broker

FROM common AS worker
RUN pip install --no-cache-dir torch==2.7.1 --index-url https://download.pytorch.org/whl/cpu &&     pip install --no-cache-dir transformers==4.57.6 'numpy>=1.26,<3' 'huggingface-hub>=0.34,<1' &&     mkdir /models && chown bank:bank /models
COPY src/individual/MLCode/ml_worker/*.py src/individual/MLCode/ml_worker/sentiment_reference.json ./ml_worker/
COPY src/individual/MLCode/review_annotation/*.py src/individual/MLCode/review_annotation/seed.json ./review_annotation/
COPY src/individual/MLCode/review_topics/*.py src/individual/MLCode/review_topics/catalog_v1.json ./review_topics/
COPY src/individual/MLCode/cluster_assigner/*.py ./cluster_assigner/
COPY deploy/fetch_models.py ./
# Deployment archives can be unpacked with umask 077. Keep code root-owned.
RUN chgrp -R "$(id -g bank)" /opt/bank && chmod -R g+rX /opt/bank
USER bank
RUN test -r review_topics/catalog_v1.json && test -r ml_worker/sentiment_reference.json && test -r review_annotation/seed.json && \
    python -c "import fetch_models, ml_worker.__main__, ml_worker.context, ml_worker.scope, review_annotation.candidate, review_annotation.model, review_topics.quality_cli"
ENV TOKENIZERS_PARALLELISM=false HF_HUB_DISABLE_TELEMETRY=1 HF_HUB_DISABLE_XET=1
CMD ["sh","-ec","python fetch_models.py && exec python -m ml_worker"]

FROM common AS api
RUN pip install --no-cache-dir 'fastapi>=0.115,<1' 'pydantic>=2.10,<3' 'uvicorn>=0.30,<1' 'PyJWT>=2.10,<3' 'psycopg[binary]>=3.2,<4' 'redis>=5,<7'
COPY docs/packages/__init__.py ./packages/
COPY docs/packages/contracts/__init__.py ./packages/contracts/
COPY docs/packages/contracts/pydantic ./packages/contracts/pydantic
COPY src/individual/BGCode/case_processing ./src/individual/BGCode/case_processing
ENV PYTHONPATH=/opt/bank/src/individual/BGCode
COPY src/individual/BECode/BE_Daev_Sprint3/consume_cases.py ./
COPY src/individual/DACode/da_storage ./da_storage
COPY src/individual/DACode/migrations ./migrations
COPY src/individual/BECode/BE_Daev_Sprint3/review_api ./review_api
COPY src/individual/BECode/BE_Daev_Sprint3/app ./app
COPY --from=ui /ui/dist ./web/dist
RUN chgrp -R "$(id -g bank)" /opt/bank && chmod -R g+rX /opt/bank
USER bank
RUN test -r app/serve.py && test -r app/gateway.py && test -r web/dist/example.json && python -c "import app.serve, app.gateway"
CMD ["python","-m","app.serve"]
