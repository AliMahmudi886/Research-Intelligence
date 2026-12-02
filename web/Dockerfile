FROM node:22-alpine@sha256:c610fcdfb1d5b4740dd70c284ed3cb16bb857e0f7166196e36a5501df7a3aa32
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ENV RESEARCH_API_URL=http://api:8000
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build
USER node
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0"]
