import { createBuilder } from './.aspire/modules/aspire.mjs';

const builder = await createBuilder();
const port = Number(process.env.FRETLINE_PORT ?? 7861);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error('FRETLINE_PORT must be an integer from 1 to 65535.');
}

await builder.addExecutable('studio', 'uv', '.', ['run', '--no-sync', 'python', '-m', 'fretline.web.app'])
    .withHttpEndpoint({ port, isProxied: false })
    .withEnvironment('FRETLINE_PORT', String(port))
    .withHttpHealthCheck({ path: '/ready' });

await builder.build().run();
