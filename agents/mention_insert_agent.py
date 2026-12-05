from langchain.agents import AgentExecutor, create_tool_calling_agent
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from tools.mention_insert_tool import insert_mention
from services.llm import get_llm

llm = get_llm("pipeline", temperature=0)

with open("prompts/db_transformer_prompt.txt", "r") as f:
    db_transformer_template = f.read()

# The scratchpad must be real messages (AIMessage tool call + ToolMessage result) for
# tool-calling models, so it goes in a MessagesPlaceholder rather than the text template.
db_transformer_prompt = ChatPromptTemplate.from_messages([
    ("human", db_transformer_template),
    MessagesPlaceholder("agent_scratchpad"),
])

tools = [insert_mention]

agent = create_tool_calling_agent(
    llm=llm,
    tools=tools,
    prompt=db_transformer_prompt,
)

# One insert per mention: cap iterations so a small model can't loop on the tool.
agent_executor = AgentExecutor(agent=agent, tools=tools, verbose=True, max_iterations=3)
