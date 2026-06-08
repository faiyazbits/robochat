import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ChatPanelComponent } from './chat-panel.component';
import { FETCH, ROBOCHAT_CONFIG } from './config';
import { IdentityService } from './identity.service';

/**
 * A controllable SSE response: the test holds the stream controller and pushes
 * frames one at a time, driving the *real* parser + service through the panel.
 */
class FakeStream {
  private controller!: ReadableStreamDefaultController<Uint8Array>;
  private readonly encoder = new TextEncoder();
  readonly response: Response;

  constructor() {
    const body = new ReadableStream<Uint8Array>({
      start: (controller) => {
        this.controller = controller;
      },
    });
    this.response = new Response(body, { status: 200 });
  }

  push(frame: string): void {
    this.controller.enqueue(this.encoder.encode(frame));
  }

  close(): void {
    this.controller.close();
  }
}

describe('ChatPanelComponent', () => {
  let fixture: ComponentFixture<ChatPanelComponent>;
  let component: ChatPanelComponent;
  let fake: FakeStream;

  function html(): string {
    return (fixture.nativeElement as HTMLElement).textContent ?? '';
  }

  /** Text of the assistant (non-user) message bubble, if rendered. */
  function assistantText(): string {
    const el = (fixture.nativeElement as HTMLElement).querySelector(
      '.message:not(.message--user)',
    );
    return el?.textContent?.trim() ?? '';
  }

  async function settle(): Promise<void> {
    // The SSE reads resolve as native promises Angular's zone doesn't track, so
    // flush a real task tick to let the for-await loop apply its signal updates
    // before driving change detection.
    await new Promise((resolve) => setTimeout(resolve, 0));
    await fixture.whenStable();
    fixture.detectChanges();
  }

  beforeEach(async () => {
    fake = new FakeStream();
    const fakeFetch = (() => Promise.resolve(fake.response)) as unknown as typeof fetch;

    await TestBed.configureTestingModule({
      imports: [ChatPanelComponent],
      providers: [
        { provide: FETCH, useValue: fakeFetch },
        {
          provide: ROBOCHAT_CONFIG,
          useValue: { apiBaseUrl: 'http://test.local', jwtSecret: 'test-secret' },
        },
      ],
    }).compileComponents();

    TestBed.inject(IdentityService).setUsername('ada');
    fixture = TestBed.createComponent(ChatPanelComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
  });

  it('hides starters and renders tokens incrementally until done', async () => {
    expect(html()).toContain('How does Search work');

    const sending = component.send('Hello world');
    await settle();

    // Starters gone, streaming in progress.
    expect(html()).not.toContain('How does Search work');
    expect(component['status']()).toBe('streaming');

    fake.push('data: {"type":"token","value":"Hello "}\r\n\r\n');
    await settle();
    expect(assistantText()).toBe('Hello');
    expect(component['status']()).toBe('streaming');

    fake.push('data: {"type":"token","value":"world"}\r\n\r\n');
    await settle();
    expect(assistantText()).toBe('Hello world');
    expect(component['status']()).toBe('streaming');

    fake.push('data: {"type":"done"}\r\n\r\n');
    fake.close();
    await sending;
    await settle();

    expect(component['status']()).toBe('idle');
  });

  /** The agent-state chip element, if rendered. */
  function chip(): HTMLElement | null {
    return (fixture.nativeElement as HTMLElement).querySelector('.agent-state');
  }

  it('shows the retrieving chip until the first token, then hides it', async () => {
    const sending = component.send('How does Search work?');
    await settle();

    fake.push('data: {"type":"agent_state","node":"retrieve","state":"retrieving"}\r\n\r\n');
    await settle();
    expect(chip()?.textContent).toContain('Retrieving from docs…');

    fake.push('data: {"type":"token","value":"Search "}\r\n\r\n');
    await settle();
    // First token arrived → chip gone, answer rendering.
    expect(chip()).toBeNull();
    expect(assistantText()).toBe('Search');

    fake.push('data: {"type":"done"}\r\n\r\n');
    fake.close();
    await sending;
    await settle();

    expect(chip()).toBeNull();
    expect(component['status']()).toBe('idle');
  });

  it('clears the chip cleanly when a turn ends with no tokens', async () => {
    const sending = component.send('How does Search work?');
    await settle();

    fake.push('data: {"type":"agent_state","node":"retrieve","state":"retrieving"}\r\n\r\n');
    await settle();
    expect(chip()).not.toBeNull();

    fake.push('data: {"type":"done"}\r\n\r\n');
    fake.close();
    await sending;
    await settle();

    // Turn ended cleanly: chip gone, no crash, back to idle.
    expect(chip()).toBeNull();
    expect(component['status']()).toBe('idle');
  });

  /** The tool-invocation chip element, if rendered. */
  function toolChip(): HTMLElement | null {
    return (fixture.nativeElement as HTMLElement).querySelector('.tool-state');
  }

  it('renders the tool chip running then resolves to the filed confirmation', async () => {
    const sending = component.send('Search crashes when I open Study List');
    await settle();

    fake.push(
      'data: {"type":"agent_state","node":"supervisor","state":"routing"}\r\n\r\n',
    );
    await settle();

    fake.push(
      'data: {"type":"tool_started","tool":"file_issue","args":{"title":"Search crashes"}}\r\n\r\n',
    );
    await settle();
    // Pending indicator while the issue is being filed.
    expect(toolChip()?.textContent).toContain('Filing your issue…');

    fake.push(
      'data: {"type":"tool_result","tool":"file_issue","ok":true,"summary":"Filed issue issue-1"}\r\n\r\n',
    );
    await settle();
    expect(toolChip()?.textContent).toContain('Issue filed');
    expect(toolChip()?.textContent).toContain('Filed issue issue-1');

    fake.push(
      'data: {"type":"token","value":"I\'ve filed your issue."}\r\n\r\n',
    );
    await settle();
    expect(assistantText()).toBe("I've filed your issue.");
    // The resolved chip persists alongside the confirmation text.
    expect(toolChip()?.textContent).toContain('Issue filed');

    fake.push('data: {"type":"done"}\r\n\r\n');
    fake.close();
    await sending;
    await settle();

    expect(component['status']()).toBe('idle');
    expect(toolChip()?.textContent).toContain('Issue filed');
  });

  it('surfaces the error state on an error frame', async () => {
    const sending = component.send('Hello');
    await settle();

    fake.push('data: {"type":"error","code":"boom","message":"It broke"}\r\n\r\n');
    fake.close();
    await sending;
    await settle();

    expect(component['status']()).toBe('error');
    expect(html()).toContain('It broke');
  });
});
