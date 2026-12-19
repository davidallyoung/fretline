import { createBuilder, OtlpProtocol } from './.aspire/modules/aspire.mjs';

const builder = await createBuilder();
const port = Number(process.env.FRETLINE_PORT ?? 7861);
if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error('FRETLINE_PORT must be an integer from 1 to 65535.');
}

const ui = process.env.FRETLINE_UI ?? 'desktop';
if (ui !== 'desktop' && ui !== 'browser') {
    throw new Error('FRETLINE_UI must be desktop or browser.');
}
const entry = ui === 'desktop' ? 'fretline.desktop' : 'fretline.web.app';
await builder.addExecutable('studio', 'uv', '..', ['run', '--no-sync', 'python', '-m', entry])
    .withHttpEndpoint({ port, isProxied: false })
    .withEnvironment('FRETLINE_PORT', String(port))
    .withEnvironment('FRETLINE_ASPIRE', '1')
    .withOtlpExporter({ protocol: OtlpProtocol.Grpc })
    .withHttpHealthCheck({ path: '/ready' });

await builder.build().run();
