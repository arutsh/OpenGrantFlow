import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import LegalPage from "./Legal";

function renderPage() {
  return render(
    <MemoryRouter>
      <LegalPage />
    </MemoryRouter>,
  );
}

describe("LegalPage", () => {
  it("renders every migrated privacy and terms section", () => {
    renderPage();

    expect(screen.getByRole("heading", { name: "Privacy Policy" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Legal status" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Information we collect" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "How we use it" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Self-hosting" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "How long we keep it" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Third-party processors" })).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Terms of Service" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The service" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "No warranty" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Acceptable use" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Changes to these terms" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { name: "Contact" })).toHaveLength(2);
  });

  it("states the current legal status without implying a registered entity", () => {
    renderPage();

    expect(
      screen.getByText(/operated by its maintainer as an open-source project/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/not yet a registered legal entity/),
    ).toBeInTheDocument();
  });

  it("describes retention qualitatively, citing only the enforced assistant period", () => {
    renderPage();

    expect(
      screen.getByText(
        /retain your information only for as long as needed to provide the service/,
      ),
    ).toBeInTheDocument();
    const dayCounts = (document.body.textContent ?? "").match(/\d+ days/g) ?? [];
    expect(dayCounts).toEqual(["90 days"]);
  });

  it("states assistant question retention and the adapted test-case exception", () => {
    renderPage();

    const retention = screen.getByText(/deleted automatically after 90 days/);
    expect(retention.textContent).toContain("questions and their ratings");
    expect(retention.textContent).toMatch(/test case adapted from a question/);
    expect(retention.textContent).toContain("no link to when or where the question was asked");
  });

  it("lists the stored assistant fields, including country but not the IP", () => {
    renderPage();

    const collected = screen.getByText(/we keep a record of each question/);
    for (const field of ["personal details", "reader type", "your country", "the answer", "rating"]) {
      expect(collected.textContent).toContain(field);
    }
    expect(collected.textContent).toContain("the IP address itself is not stored");
    expect(collected.textContent).toContain("not linked to an account");
  });

  it("states the assistant evaluation purpose, test-case use and legal basis", () => {
    renderPage();

    const use = screen.getByText(/evaluate and improve the assistant's answers/);
    expect(use.textContent).toContain("maintainer reviews them");
    expect(use.textContent).toContain("anonymised test case");
    expect(use.textContent).toContain("legitimate interest");
  });

  it("lists the current subprocessors, noting the Anthropic US transfer", () => {
    renderPage();

    const processors = screen.getByText(/Hetzner \(infrastructure, EU\)/);
    expect(processors).toBeInTheDocument();
    expect(processors.textContent).toContain("Mailjet and MailerSend");
    expect(processors.textContent).toContain("Grafana Cloud");
    expect(processors.textContent).toMatch(/Anthropic.*transfer of data outside the EU\/EEA to the US/);
  });

  it("discloses where website-assistant questions go", () => {
    renderPage();

    const disclosure = screen.getByText(/questions you type into it are sent to Anthropic/);
    expect(disclosure.textContent).toContain("our own platform account");
    expect(disclosure.textContent).toContain("outside the EU/EEA to the US");
    expect(disclosure.textContent).toMatch(/remove personal details such as email addresses, phone numbers/);
    expect(disclosure.textContent).toContain("best effort");
    expect(screen.getByRole("link", { name: "IP to Country Lite by DB-IP" })).toHaveAttribute(
      "href",
      "https://db-ip.com",
    );
  });

  it("never says assistant questions are not stored", () => {
    renderPage();

    expect(document.body.textContent).not.toMatch(/do not store these questions/i);
  });

  it("provides a named contact address alongside the contact form", () => {
    renderPage();

    const privacyEmail = screen.getByRole("link", { name: "privacy@opengrantflow.com" });
    expect(privacyEmail).toHaveAttribute("href", "mailto:privacy@opengrantflow.com");

    const contactLinks = screen.getAllByRole("link", { name: "contact form" });
    expect(contactLinks.length).toBeGreaterThanOrEqual(2);
    for (const link of contactLinks) {
      expect(link).toHaveAttribute("href", "/contact");
    }
  });
});
