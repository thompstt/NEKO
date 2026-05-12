import SwiftUI

@main
struct NEKOApp: App {
    @State private var router = AppRouter()
    private let libraryStore: LibraryStore
    private let libraryViewModel: LibraryViewModel

    init() {
        LibraryMigration.runIfNeeded()
        guard let store = try? LibraryStore() else {
            fatalError("LibraryStore could not be initialised")
        }
        let connection = ServerConnection()
        let client = NEKOClient(connection: connection)
        self.libraryStore = store
        self.libraryViewModel = LibraryViewModel(store: store, client: client)
    }

    var body: some Scene {
        WindowGroup {
            rootView
                .frame(minWidth: 360, minHeight: 260)
        }
        .windowStyle(.titleBar)

        Settings {
            SettingsView()
        }
    }

    @ViewBuilder
    private var rootView: some View {
        switch router.current {
        case .welcome:
            WelcomeView(
                libraryStore: libraryStore,
                libraryViewModel: libraryViewModel,
                router: router
            )
        case .library:
            LibraryView(viewModel: libraryViewModel, router: router)
        case .workspace(let handle):
            MainWorkspaceView(
                handle: handle,
                libraryStore: libraryStore,
                libraryViewModel: libraryViewModel,
                router: router
            )
        }
    }
}
