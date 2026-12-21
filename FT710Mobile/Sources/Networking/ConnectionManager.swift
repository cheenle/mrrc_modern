import Foundation

/// Manages 4 WebSocket connections to the FT710 FastAPI backend.
@MainActor
final class ConnectionManager: ObservableObject {
    private(set) var serverHost: String
    private let entryHost: String
    private var directHosts: [String] = []
    private var directCooldownUntil: TimeInterval = 0
    private var activeIsDirect = false
    private(set) var password: String?

    private(set) var ctrl: WebSocketConnection!
    private(set) var audioRX: WebSocketConnection!
    private(set) var audioTX: WebSocketConnection!
    private(set) var spectrum: WebSocketConnection!

    @Published var ctrlConnected     = false
    @Published var audioRXConnected  = false
    @Published var audioTXConnected  = false
    @Published var spectrumConnected = false
    @Published var errorMessage: String?

    init(serverHost: String = "radio.vlsc.net:8888",
         password: String? = nil) {
        self.serverHost = serverHost
        self.entryHost = serverHost
        self.password = password
        createSockets()
    }

    func updateCredentials(password: String?) {
        self.password = password
        disconnectAll()
        createSockets()
    }

    func connectAll() {
        ctrl.connect()
        audioRX.connect()
        audioTX.connect()
        spectrum.connect()
    }

    func disconnectAll() {
        ctrl.disconnect()
        audioRX.disconnect()
        audioTX.disconnect()
        spectrum.disconnect()
        ctrlConnected = false
        audioRXConnected = false
        audioTXConnected = false
        spectrumConnected = false
    }

    func sendControl(_ jsonString: String) {
        ctrl.send(text: jsonString)
    }

    // MARK: - P2P discovery

    /// 登录拿到 token 后调用：查询 /api/p2p → 探活直连 → 切 serverHost 并重建 sockets。
    func discoverP2P(token: String, completion: @escaping () -> Void) {
        let entry = entryHost
        guard let url = URL(string: "https://\(entry)/api/p2p") else { completion(); return }
        var req = URLRequest(url: url)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        URLSession.shared.dataTask(with: req) { [weak self] data, resp, _ in
            guard let self = self else { return }
            var hosts: [String] = []
            if let data = data, let r = resp as? HTTPURLResponse, (200..<300).contains(r.statusCode) {
                hosts = P2PSelector.parseDirectHosts(data)
            }
            DispatchQueue.main.async {
                self.directHosts = hosts
                let now = Date().timeIntervalSince1970
                let chosen = P2PSelector.chooseHost(entryHost: entry, directHosts: hosts,
                                                    now: now,
                                                    cooldownUntil: self.directCooldownUntil)
                self.serverHost = chosen
                self.activeIsDirect = (chosen != entry)
                self.createSockets()
                completion()
                if self.activeIsDirect { self.scheduleDirectFallback() }
            }
        }.resume()
    }

    private func scheduleDirectFallback() {
        guard activeIsDirect else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 4.0) { [weak self] in
            guard let self = self, self.activeIsDirect,
                  !(self.ctrlConnected || self.audioRXConnected || self.spectrumConnected) else { return }
            self.directCooldownUntil = Date().timeIntervalSince1970 + 60
            self.activeIsDirect = false
            self.serverHost = self.entryHost
            self.createSockets()
            self.connectAll()
        }
    }

    func p2pStatusText() -> String {
        if activeIsDirect { return "direct:\(serverHost)" }
        return directHosts.isEmpty ? "relay" : "relay (fallback)"
    }

    // MARK: - Private

    private func createSockets() {
        let auth = activeIsDirect ? password : nil
        ctrl     = WebSocketConnection(serverHost: serverHost, endpoint: "/WSradio",
                                        password: password, authorization: auth)
        audioRX  = WebSocketConnection(serverHost: serverHost, endpoint: "/WSaudioRX",
                                        password: password, authorization: auth)
        audioTX  = WebSocketConnection(serverHost: serverHost, endpoint: "/WSaudioTX",
                                        password: password, authorization: auth)
        spectrum = WebSocketConnection(serverHost: serverHost, endpoint: "/WSspectrum",
                                        password: password, authorization: auth)
        setupCallbacks()
    }

    private func setupCallbacks() {
        ctrl.onConnected = { [weak self] in
            self?.ctrlConnected = true
        }
        audioRX.onConnected = { [weak self] in self?.audioRXConnected = true }
        audioTX.onConnected = { [weak self] in self?.audioTXConnected = true }
        spectrum.onConnected = { [weak self] in self?.spectrumConnected = true }

        ctrl.onDisconnected = { [weak self] _ in self?.ctrlConnected = false }
        audioRX.onDisconnected = { [weak self] _ in self?.audioRXConnected = false }
        audioTX.onDisconnected = { [weak self] _ in self?.audioTXConnected = false }
        spectrum.onDisconnected = { [weak self] _ in self?.spectrumConnected = false }

        ctrl.onError = { [weak self] e in self?.logError("CTRL", e) }
        audioRX.onError = { [weak self] e in self?.logError("AudioRX", e) }
        audioTX.onError = { [weak self] e in self?.logError("AudioTX", e) }
        spectrum.onError = { [weak self] e in self?.logError("Spectrum", e) }
    }

    private func logError(_ tag: String, _ err: Error) {
        let msg = "[\(tag)] \(err.localizedDescription)"
        errorMessage = msg
        print("⚠️ \(msg)")
    }
}

enum P2PSelector {
    static func parseDirectHosts(_ data: Data) -> [String] {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let urls = obj["urls"] as? [String] else { return [] }
        var out: [String] = []
        for raw in urls {
            guard raw.hasPrefix("https://") else { continue }
            let host = String(raw.dropFirst("https://".count))
                .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
            if !host.isEmpty && !out.contains(host) { out.append(host) }
        }
        return out
    }

    static func chooseHost(entryHost: String, directHosts: [String], now: TimeInterval,
                           cooldownUntil: TimeInterval) -> String {
        if now >= cooldownUntil, let first = directHosts.first(where: { $0 != entryHost }) {
            return first
        }
        return entryHost
    }
}
