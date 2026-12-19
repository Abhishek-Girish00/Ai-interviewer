import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom";
import { JobsPage } from "../src/pages/JobsPage";

vi.mock("../src/api/client", () => ({
  api: {
    listJobs: vi.fn().mockResolvedValue({
      jobs: [
        {
          job_id: "backend_python_junior",
          title: "Backend Python Engineer (Junior)",
          family: "backend",
          seniority: "junior",
          technologies: ["python", "sql"],
          version: 1,
          sha256: "abcdef1234567890",
        },
      ],
    }),
    getJob: vi.fn().mockResolvedValue({
      job_id: "backend_python_junior",
      title: "Backend Python Engineer (Junior)",
      family: "backend",
      seniority: "junior",
      technologies: ["python", "sql"],
      version: 1,
      sha256: "abcdef1234567890",
      markdown_text: "## Requirements\n- Python scripting",
      requirements: [{ id: "req_1", text: "Python scripting", must_have: true }],
    }),
    checkJob: vi.fn(),
    convertJob: vi.fn(),
    matchJobs: vi.fn(),
    duplicateJob: vi.fn(),
    editJob: vi.fn(),
    exportJobUrl: (id: string) => `/api/jobs/${id}/export`,
  },
}));

describe("JobsPage", () => {
  it("renders library list and engine-parsed requirements preview", async () => {
    render(<JobsPage />);
    expect(screen.getByText("Job Description Library")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Python scripting")).toBeInTheDocument();
    });
    expect(screen.getByText(/1 must-have, 0 nice-to-have/)).toBeInTheDocument();
  });
});
