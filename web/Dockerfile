FROM node:22-alpine
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ENV RESEARCH_API_URL=http://api:8000
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build
USER node
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0"]
