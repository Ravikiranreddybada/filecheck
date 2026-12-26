import { BrowserRouter, Route, Routes } from "react-router";
import { AllSpecs } from "./checkout/AllSpecs";
import { BulkPage } from "./checkout/BulkPage";
import { GroupPage } from "./checkout/GroupPage";
import { Home } from "./checkout/Home";
import { SpecPage } from "./checkout/SpecPage";
import { DevChat } from "./dev/DevChat";
import { OpsApp } from "./ops/OpsApp";
import { OrderPage } from "./order/OrderPage";
import { PayPage } from "./order/PayPage";
import { Shell } from "./shared/ui";

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/g/:slug" element={<GroupPage />} />
        <Route path="/specs" element={<AllSpecs />} />
        <Route path="/s/:code" element={<SpecPage />} />
        <Route path="/bulk" element={<BulkPage />} />
        <Route path="/o/:id" element={<OrderPage />} />
        <Route path="/pay/:id" element={<PayPage />} />
        <Route path="/ops/*" element={<OpsApp />} />
        <Route path="/dev/chat" element={<DevChat />} />
        <Route path="*" element={<Shell><h1 className="text-xl font-bold">Page not found</h1></Shell>} />
      </Routes>
    </BrowserRouter>
  );
}
