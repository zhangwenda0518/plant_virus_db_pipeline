import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react-swc'

// https://vitejs.dev/config/
export default defineConfig(({ command, mode }) => {
	const env = loadEnv(mode, process.cwd(), '')
	return {
		base: process.env.VITE_BASE || env.VITE_BASE || (env.VITE_OFFLINE_VERSION === "true" ? "/" : "/tools/wasm-consensus/"),
		plugins: [react()],
		build: {
			sourcemap: true,
		}
	}
})
