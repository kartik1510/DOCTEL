import { ConversationSidebar } from "@/components/chat/conversation-sidebar";

export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="-mx-4 -my-6 flex md:-mx-6">
      <ConversationSidebar className="hidden md:flex" />
      <div className="flex-1 px-4 py-6 md:px-6">{children}</div>
    </div>
  );
}
