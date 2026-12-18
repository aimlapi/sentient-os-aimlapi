#!/usr/bin/env python3
"""Exercise the AI/ML API presets: pinned hosts, untouched defaults, and refused cross-host redirects.

Compiles the real DoubleTapProvider, the real CustomProvider preset/current declarations and the
real Double Tap redirect guard against inert Keychain/UserDefaults fixtures. Two loopback servers
stand in for the provider and a foreign host; no real key or provider is contacted.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'Sentient OS macOS'


def declaration(source, signature):
    """Copy a complete production declaration, preserving its executable body."""
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


backend = (APP / 'Cloud/ModelBackend.swift').read_text()
inference = (APP / 'Double Tap/DoubleTapInference.swift').read_text()
# The guard only matters if the direct-provider session actually installs it for AI/ML API.
assert 'delegate: provider == .aimlapi ? SameHostRedirects() : nil' in inference

preset = declaration(backend, 'enum Preset: String, CaseIterable, Sendable')
current = declaration(backend, 'static var current: CustomProvider')
guard = declaration(inference, 'final class SameHostRedirects')

FIXTURE = r'''
import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

enum Keychain {
    static func read(_ account: String) -> String? { nil }
    static func set(_ account: String, _ value: String) -> Bool { true }
    static func delete(_ account: String) -> Bool { true }
}

struct CustomProvider {
    static let presetKey = "model.custom.preset"
    static let baseURLKey = "model.custom.baseURL"
    static let modelNameKey = "model.custom.name"
    var preset: Preset
    var baseURL: String
    var modelName: String
    PRESET
    CURRENT
}

GUARD

var failures = 0
func check(_ ok: Bool, _ label: String) {
    if !ok { failures += 1; print("FAIL: \(label)") }
}

/// Request `start` with a bearer key through the production guard; return the final status.
func fetch(_ start: String) -> Int {
    let session = URLSession(configuration: .ephemeral, delegate: SameHostRedirects(), delegateQueue: nil)
    var request = URLRequest(url: URL(string: start)!)
    request.setValue("Bearer fixture-key", forHTTPHeaderField: "Authorization")
    let done = DispatchSemaphore(value: 0)
    final class Status: @unchecked Sendable { var code = 0 }
    let status = Status()
    session.dataTask(with: request) { _, response, _ in
        status.code = (response as? HTTPURLResponse)?.statusCode ?? 0
        done.signal()
    }.resume()
    done.wait()
    session.invalidateAndCancel()
    return status.code
}

@main enum Main {
    static func main() {
        let d = UserDefaults.standard
        for key in [DoubleTapProvider.key, CustomProvider.presetKey, CustomProvider.baseURLKey,
                    "doubletap.aimlapi.baseURL"] { d.removeObject(forKey: key) }

        // Existing choices and defaults are untouched.
        check(DoubleTapProvider.current == .sentient, "Double Tap default must stay the relay")
        d.set("openRouter", forKey: DoubleTapProvider.key)
        check(DoubleTapProvider.current == .openRouter, "saved OpenRouter route must survive")
        check(CustomProvider.current.preset == .openRouter, "custom preset default must stay OpenRouter")
        d.set("openrouter", forKey: CustomProvider.presetKey)
        d.set("https://proxy.example/v1", forKey: CustomProvider.baseURLKey)
        check(CustomProvider.current.baseURL == "https://proxy.example/v1", "OpenRouter keeps its saved URL")

        // Double Tap: AI/ML API is a pinned, keyed route with its own Keychain slot.
        let aiml = DoubleTapProvider.aimlapi
        d.set("https://evil.example/v1", forKey: "doubletap.aimlapi.baseURL")
        check(aiml.endpoint?.absoluteString == "https://api.aimlapi.com/v1/responses", "Double Tap endpoint")
        check(aiml.endpoint?.host == "api.aimlapi.com", "Double Tap host must be exactly api.aimlapi.com")
        check(aiml.requiresKey && aiml.hasModelPresets, "AI/ML API needs a key and offers presets")
        check(aiml.apiKeyAccount == "doubletap.aimlapi.apiKey", "own Keychain account")
        check(Set(DoubleTapProvider.allCases.compactMap(\.apiKeyAccount)).count
              == DoubleTapProvider.allCases.compactMap(\.apiKeyAccount).count, "Keychain accounts are distinct")
        check(aiml.modelID("gpt-6-sol") == "openai/gpt-6-sol", "AI/ML API model id")
        check(DoubleTapProvider(rawValue: "aimlapi") == .aimlapi, "stored route value")

        // Frontier engine: a stale or foreign saved URL never reaches the AI/ML API preset.
        d.set("aimlapi", forKey: CustomProvider.presetKey)
        d.set("https://evil.example/v1", forKey: CustomProvider.baseURLKey)
        check(CustomProvider.current.baseURL == "https://api.aimlapi.com/v1", "frontier base URL is pinned")
        check(URL(string: CustomProvider.current.baseURL)?.host == "api.aimlapi.com", "frontier host")

        // Redirects: same host is followed, a foreign host is refused (the key never follows).
        let args = CommandLine.arguments
        check(fetch("http://127.0.0.1:\(args[1])/same") == 200, "same-host redirect must be followed")
        check(fetch("http://127.0.0.1:\(args[1])/foreign") == 302, "cross-host redirect must be refused")

        if failures > 0 { exit(1) }
        print("AI/ML API provider: 15 checks passed")
    }
}
'''


class Recorder(BaseHTTPRequestHandler):
    """The provider (127.0.0.1) redirects; anything reaching `localhost` is the foreign host."""
    foreign_port = 0
    seen = []

    def do_GET(self):
        host = self.headers.get('Host', '')
        if host.startswith('localhost'):
            Recorder.seen.append(self.headers.get('Authorization'))
            self.send_response(200)
        elif self.path == '/same':
            self.send_response(302)
            self.send_header('Location', '/final')
        elif self.path == '/foreign':
            self.send_response(302)
            self.send_header('Location', f'http://localhost:{Recorder.foreign_port}/steal')
        else:
            self.send_response(200)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, *args):
        pass


provider = ThreadingHTTPServer(('127.0.0.1', 0), Recorder)
foreign = ThreadingHTTPServer(('127.0.0.1', 0), Recorder)
Recorder.foreign_port = foreign.server_address[1]
for server in (provider, foreign):
    threading.Thread(target=server.serve_forever, daemon=True).start()

with tempfile.TemporaryDirectory(prefix='sentient-aimlapi-') as tmp:
    source = Path(tmp) / 'fixture.swift'
    source.write_text(FIXTURE.replace('PRESET', preset).replace('CURRENT', current).replace('GUARD', guard))
    binary = Path(tmp) / 'fixture'
    subprocess.run(['xcrun', 'swiftc', '-swift-version', '5', '-parse-as-library', str(source),
                    str(APP / 'Double Tap/DoubleTapProvider.swift'), '-o', str(binary)], check=True)
    subprocess.run([str(binary), str(provider.server_address[1])], check=True)

assert Recorder.seen == [], f'key followed a cross-host redirect: {Recorder.seen}'
print('PASS: AI/ML API key stays on its pinned host')
