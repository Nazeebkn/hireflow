import AppRoutes from "./routes/AppRoutes";
import { NotificationSocketProvider } from "./components/notifications/NotificationSocketProvider";



function App() {
  return (
    <NotificationSocketProvider>
      <AppRoutes />
    </NotificationSocketProvider>
  );
}

export default App;